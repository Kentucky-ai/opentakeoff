"""What one assistant turn changed, in code: the takeoff and estimate before and after, every difference named.

Live 2026-11-05 (Coffee Shop, a new customer's run): asked to fix four things, the assistant did one and changed an
unrelated base (FTB-2 79 -> 159 LF) without a word; a later turn left two copies of one base set (16 runs on 8 walls);
eight prices in one message became one, and the rest were dropped without saying so. The model's own account of a turn
is not evidence of what the turn did, so the server keeps the ledger:

* ``snapshot`` - per condition and unit, the quantity on the canvas (pencil included, rejected excluded) and, when the
  project has an estimate, every priced line's quantity, unit price and extended cost, plus the bid total;
* ``diff`` - every quantity / estimate line that moved between the turn's start and end;
* ``classify`` - each change is ``requested`` (the message names its finish, or names none: a broad ask), ``implied``
  (the follow-on of what was asked: room work moves floor areas, and base on a sheet whose floors it re-cut; a stated
  price moves its lines) or ``unrequested``;
* ``duplicates`` - same-condition shapes the turn ADDED on top of one already there (overlap_guard, same condition only);
* ``requested_items`` / ``check_requested`` - the distinct changes the person's message asked for (each stated price,
  pack and waste: stated_changes; each clause naming a finish or a room), each done / waiting for approval / not done;
* ``enforce`` - the reply names every change the person did not ask for, every duplicate and every dropped request: a
  line is added in code when the model's words leave one out. Nothing is changed silently.

Pure functions over the annotations / priced dicts, plus two thin readers of the stored project; no model call.
"""
from __future__ import annotations

import logging
from agent_runtime.calibration import uniform_upp, uniform_upp_of, shape_upp
import os
import re

import stated_changes

log = logging.getLogger("spline")

EPS = 0.005                     # quantities and dollars are compared to the half cent
DEDUCT_ROLES = {"deduct", "surface_deduct"}
MAX_NAMED = 8                   # changes listed in the reply itself; the rest are in the turn's change list

# a finish / condition code as people type it: FT-1, ftb2, LVT-201, CPT-1A, and "WT-1/2" for WT-1 and WT-2
_CODE = re.compile(r"(?<![\w$.])([A-Za-z]{1,5})-?(\d{1,3}[A-Za-z]?)((?:\s*/\s*\d{1,3}[A-Za-z]?)*)(?![\w])")
_NOT_CODE = {"X", "AND", "OR", "TO", "AT", "OF", "ON", "IN", "BY", "PER", "NO", "RM", "ROOM", "SHEET", "PAGE", "P", "STEP",
             "LEVEL", "FLOOR", "TYPE", "CTN", "PC", "PCS", "LF", "SF", "SY", "EA"}
_ROOM_WORK = re.compile(r"\b(split|re-?cut|re-?shape|re-?trace|trace|redraw|room|rooms|area|areas|floor|floors|add\s+(?:room\s+)?\d|"
                        r"behind\s+the|strip|outline|boundary|piece)\b", re.I)
_PRICE_WORDS = re.compile(r"\b(price|pricing|priced|rate|rates|labor|material|cost|waste|carton|margin|markup)\b", re.I)
_ACTION = re.compile(r"\b(add|split|change|set|fix|remove|delete|drop|trace|measure|re-?cut|move|make|use|put|carry|"
                     r"deduct|subtract|exclude|check|verify|find|redraw|re-?trace|include|do|"
                     r"include|take|get|pull|read|re-?do|correct|update|price|apply|follow|assign|re-?tag|mark|count|"
                     r"run|extend|shorten|close|merge|keep|dismiss|derive)\b", re.I)
_WORK_VERB = re.compile(r"\b(add|split|trace|measure|remove|delete|fix|follow|move|re-?cut|take|count|merge|assign)\b", re.I)
_ROOM_REF = re.compile(r"\b(?:room\s+)?(\d{3}[A-Za-z]?)\b|\b(dining|kitchen|prep\s+kitchen|restroom|toilet|lobby|corridor|"
                       r"office|storage|vestibule|counter|bath(?:room)?|bedroom|closet|hall(?:way)?|entry|breakroom)\b", re.I)


def norm(text) -> str:
    return re.sub(r"[\s\-_.]", "", str(text or "")).upper()


def codes(text: str) -> set[str]:
    """The finish / condition codes a text names, normalized (FT-1 -> FT1); "WT-1/2" names WT1 and WT2."""
    out = set()
    for m in _CODE.finditer(text or ""):
        letters, num, more = m.group(1).upper(), m.group(2).upper(), m.group(3) or ""
        if letters in _NOT_CODE or (letters == "A" and len(num) >= 3):   # a sheet number (A601) is not a finish
            continue
        out.add(letters + num)
        for extra in re.findall(r"\d{1,3}[A-Za-z]?", more):
            out.add(letters + extra.upper())
    return out


# ── the snapshot ──────────────────────────────────────────────────────────────────────────────────────────────────

def _num(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def shape_measure(shape: dict) -> tuple[str, float]:
    """(unit, signed quantity) one shape adds to its condition: a free deduct subtracts; one already cut into its
    parent (cuts_shape_id) adds nothing."""
    c = shape.get("_measured") or (shape.get("computed") if isinstance(shape.get("computed"), dict) else {}) or {}
    role = str(shape.get("measure_role") or "floor_area")
    if role in DEDUCT_ROLES or shape.get("deduct"):
        if shape.get("cuts_shape_id"):
            return "SF", 0.0
        return "SF", -abs(_num(c.get("area_sf") or c.get("sf")))
    if role == "count" or len(shape.get("verts_norm") or []) == 1:
        return "EA", _num(c.get("count") or 1)
    if role in ("linear", "base", "transition", "length", "perimeter"):
        return "LF", _num(c.get("perimeter_lf") or c.get("length_lf") or c.get("lf") or c.get("net_lf"))
    return "SF", _num(c.get("area_sf") or c.get("sf") or c.get("wall_sf"))


def _live(shape) -> bool:
    return isinstance(shape, dict) and bool(shape.get("id")) and not (shape.get("origin") or {}).get("rejected")


def condition_label(cond: dict | None, cid: str = "") -> str:
    cond = cond or {}
    tag = str(cond.get("finish_tag") or cond.get("tag") or "").strip()
    name = str(cond.get("name") or "").strip()
    if tag and name and norm(tag) not in norm(name):
        return f"{tag} {name}"
    return tag or name or cid or "untagged"


def takeoff_quantities(ann: dict) -> dict:
    """{"<condition id>|<unit>": {condition_id, label, tag, unit, qty, shapes, pending, role}} over every live shape."""
    conds = {c.get("id"): c for c in (ann or {}).get("conditions") or [] if isinstance(c, dict) and c.get("id")}
    rows: dict = {}
    for s in (ann or {}).get("shapes") or []:
        if not _live(s) or not s.get("condition_id"):
            continue
        cid = str(s["condition_id"])
        unit, q = shape_measure(s)
        cond = conds.get(cid) or {}
        row = rows.setdefault(f"{cid}|{unit}", {
            "condition_id": cid, "label": condition_label(cond, cid), "tag": str(cond.get("finish_tag") or cond.get("tag") or ""),
            "unit": unit, "qty": 0.0, "shapes": 0, "pending": 0, "roles": set(), "sheets": set(), "ids": {}})
        o = s.get("origin") if isinstance(s.get("origin"), dict) else {}
        row["ids"][str(s["id"])] = " ".join(str(x) for x in (s.get("label"), o.get("room"), o.get("room_label"),
                                                             o.get("room_number")) if x)
        row["qty"] += q
        row["shapes"] += 1
        row["roles"].add(str(s.get("measure_role") or "floor_area"))
        if s.get("sheet_id"):
            row["sheets"].add(str(s["sheet_id"]))
        if (s.get("origin") or {}).get("reviewed") is False:
            row["pending"] += 1
    for row in rows.values():
        row["qty"] = round(row["qty"], 2)
        row["roles"] = sorted(row["roles"])
        row["sheets"] = sorted(row["sheets"])
    return rows


def estimate_lines(priced: dict | None, model=None) -> dict | None:
    """{"lines": {key: {label, finish_tag, item, role, unit, qty, unit_price, extended}}, "bid_total"} or None."""
    if not isinstance(priced, dict):
        return None
    import estimate_diff
    out = {}
    for key, line in estimate_diff._group(priced, model).items():
        tag = str(line.get("finish_tag") or "")
        item = str(line.get("item") or "")
        role = str(line.get("role") or "")
        label = " ".join(x for x in (tag, item or role) if x) + (f" (alt {line['alternate']})" if line.get("alternate") else "")
        out["|".join(str(k) for k in key)] = {
            "label": label, "finish_tag": tag, "item": item, "role": role, "unit": str(line.get("unit") or ""),
            "qty": line.get("qty"), "unit_price": line.get("unit_price"), "extended": line.get("extended")}
    return {"lines": out, "bid_total": (priced.get("totals") or {}).get("bid_total")}


def snapshot_of(ann: dict, priced: dict | None = None, model=None) -> dict:
    return {"quantities": takeoff_quantities(ann),
            "shape_ids": sorted(str(s["id"]) for s in (ann or {}).get("shapes") or [] if _live(s)),
            "estimate": estimate_lines(priced, model)}


def measure_from_vertices(project_id: str, ann: dict) -> None:
    """Shapes the assistant proposed carry no ``computed`` until a canvas opens them (the canvas writes it), so a
    ledger read off ``computed`` saw a fresh base set as 0 LF (live 2026-11-06, Coffee Shop run B: the reply said FTB-1
    213 LF, the change list "new: 0 LF"). Measure those from their vertices and the sheet's scale, the way
    main._linear_totals does, into ``_measured`` (never stored)."""
    import math
    try:
        import main
        import sheet_image
    except Exception:   # noqa: BLE001
        return
    upp = {s.get("sheet_id"): uniform_upp(s) for s in ann.get("sheets") or [] if isinstance(s, dict)}
    frame: dict = {}
    for s in ann.get("shapes") or []:
        comp = s.get("computed") if isinstance(s.get("computed"), dict) else {}
        # a computed block that measures nothing (a wall run written with area_sf 0 off a floor that had no perimeter
        # yet) is measured from the vertices too (live 2026-11-06, Coffee Shop run D: a 1,397.93 SF WT-1 run read as 0)
        measured = any(_num(comp.get(k)) for k in ("area_sf", "sf", "wall_sf", "perimeter_lf", "length_lf", "lf", "net_lf", "count"))
        if not _live(s) or measured:
            continue
        sid, pts = s.get("sheet_id"), s.get("verts_norm") or []
        if not sid or len(pts) < 2:
            continue
        if sid not in frame:
            try:
                w, h, _rot = sheet_image.sheet_page_pt(main.store.PROJECTS_DIR / project_id / "source", sid)
                frame[sid] = (w * 2.0 * upp.get(sid, 0.0), h * 2.0 * upp.get(sid, 0.0))
            except Exception:   # noqa: BLE001
                frame[sid] = (0.0, 0.0)
        fx, fy = frame[sid]
        if not fx or not fy:
            continue
        xy = [(p[0] * fx, p[1] * fy) for p in pts]
        role = str(s.get("measure_role") or "floor_area")
        if role == "surface_area" and s.get("height_ft"):
            run = sum(math.hypot(xy[i][0] - xy[i - 1][0], xy[i][1] - xy[i - 1][1]) for i in range(1, len(xy)))
            # an elevation face or a room's wall run: run x height, less the openings recorded on it (main._deduct_openings)
            off = float(((s.get("origin") or {}).get("derived") or {}).get("openings_sf") or 0)
            s["_measured"] = {"area_sf": round(max(0.0, run * float(s["height_ft"]) - off), 2)}
        elif role in ("linear", "base", "transition", "length", "perimeter"):
            lf = sum(math.hypot(xy[i][0] - xy[i - 1][0], xy[i][1] - xy[i - 1][1]) for i in range(1, len(xy)))
            lf -= float(((s.get("origin") or {}).get("derived") or {}).get("openings_lf") or 0)
            s["_measured"] = {"length_lf": round(max(0.0, lf), 2)}
        elif len(xy) >= 3:
            area = abs(sum(xy[i - 1][0] * xy[i][1] - xy[i][0] * xy[i - 1][1] for i in range(len(xy)))) / 2.0
            s["_measured"] = {"area_sf": round(area, 2)}


def enabled() -> bool:
    return os.environ.get("OTP_TURN_LEDGER", "1").strip().lower() not in ("0", "false", "off", "no")


def snapshot(project_id: str, *, estimate: bool = True) -> dict | None:
    """The stored project as a turn starts or ends; None when it cannot be read (the turn runs without a ledger)."""
    if not enabled():
        return None
    try:
        import main
        with main.project_write_lock(project_id), main._ANN_LOCK:
            ann = main._read_annotations(project_id)
    except Exception:   # noqa: BLE001 - a ledger is a check on the turn, never a reason it fails
        log.warning("turn ledger: annotations unread for %s", project_id, exc_info=True)
        return None
    priced = model = None
    if estimate:
        try:
            from modules.estimator_guide import pipeline
            model = pipeline.load_model(project_id)
            if model is not None and (model.estimate_lines or model.scope_items):
                import bid_freeze
                priced = bid_freeze.priced_for(project_id, live=True, model=model)
        except Exception:   # noqa: BLE001 - an estimate that cannot be priced is left out of the ledger
            log.info("turn ledger: estimate unpriced for %s", project_id, exc_info=True)
            priced = None
    measure_from_vertices(project_id, ann)
    snap = snapshot_of(ann, priced, model)
    snap["_ann"] = ann          # the after-state's shapes, for the duplicate check (never sent to the client)
    return snap


def sheet_info(project_id: str, before: dict | None, after: dict | None) -> dict:
    """overlap_api.sheet_info for the sheets of the shapes the turn added ({} when there are none or it cannot be read)."""
    if not before or not after:
        return {}
    new = set(after.get("shape_ids") or []) - set(before.get("shape_ids") or [])
    ann = after.get("_ann") or {}
    sheets = {s.get("sheet_id") for s in ann.get("shapes") or [] if isinstance(s, dict) and s.get("id") in new}
    if not sheets:
        return {}
    try:
        import overlap_api
        return overlap_api.sheet_info(project_id, ann, sheets)
    except Exception:   # noqa: BLE001 - shapes are then compared in page units
        log.info("turn ledger: sheet info unread for %s", project_id, exc_info=True)
        return {}


# ── the diff ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _moved(a, b) -> bool:
    if a is None or b is None:
        return (a is None) != (b is None)
    return abs(float(a) - float(b)) > EPS


def diff(before: dict, after: dict) -> list[dict]:
    """Every quantity and estimate line that moved, quantities first, in a stable order."""
    out = []
    bq, aq = (before or {}).get("quantities") or {}, (after or {}).get("quantities") or {}
    for key in sorted(set(bq) | set(aq), key=lambda k: ((aq.get(k) or bq.get(k))["label"], k)):
        old, new = bq.get(key), aq.get(key)
        b = old["qty"] if old else 0.0
        a = new["qty"] if new else 0.0
        shapes_moved = (old or {}).get("shapes", 0) != (new or {}).get("shapes", 0)
        if not _moved(b, a) and not shapes_moved:
            continue
        base = new or old
        # the rooms of the shapes this turn added or removed (a re-traced "102 DRIVE THRU"): a room-only ask is matched
        # on these (live 2026-11-06, Coffee Shop run D: the drive-thru was re-traced and the check said "no change names 102")
        bi, ai = (old or {}).get("ids") or {}, (new or {}).get("ids") or {}
        rooms = sorted({lbl for i, lbl in {**bi, **ai}.items() if lbl and ((i in bi) != (i in ai))})
        out.append({"kind": "quantity", "key": key, "condition_id": base["condition_id"], "label": base["label"],
                    "rooms": rooms,
                    "tag": base["tag"], "unit": base["unit"], "roles": base["roles"], "sheets": base["sheets"],
                    "before": round(b, 2), "after": round(a, 2), "delta": round(a - b, 2),
                    "shapes_before": (old or {}).get("shapes", 0), "shapes_after": (new or {}).get("shapes", 0),
                    "new": old is None, "removed": new is None})
    be, ae = (before or {}).get("estimate"), (after or {}).get("estimate")
    if be is not None and ae is not None:
        bl, al = be.get("lines") or {}, ae.get("lines") or {}
        for key in sorted(set(bl) | set(al), key=lambda k: ((al.get(k) or bl.get(k))["label"], k)):
            old, new = bl.get(key) or {}, al.get(key) or {}
            if not (_moved(old.get("extended"), new.get("extended")) or _moved(old.get("unit_price"), new.get("unit_price"))
                    or _moved(old.get("qty"), new.get("qty"))):
                continue
            base = new or old
            out.append({"kind": "estimate_line", "key": key, "label": base["label"], "tag": base["finish_tag"],
                        "role": base["role"], "unit": base["unit"],
                        "before": old.get("extended"), "after": new.get("extended"),
                        "qty_before": old.get("qty"), "qty_after": new.get("qty"),
                        "unit_price_before": old.get("unit_price"), "unit_price_after": new.get("unit_price"),
                        "new": not old, "removed": not new})
        if _moved(be.get("bid_total"), ae.get("bid_total")):
            out.append({"kind": "bid_total", "key": "bid_total", "label": "Estimate total", "tag": "",
                        "before": be.get("bid_total"), "after": ae.get("bid_total")})
    return out


# ── what the person asked for ─────────────────────────────────────────────────────────────────────────────────────

_KIND_WORDS = {"base": re.compile(r"\b(base|cove|wall\s*base|skirting)\b", re.I),
               "transition": re.compile(r"\b(transitions?|thresholds?|reducers?)\b", re.I),
               "wall": re.compile(r"\bwall\s*(tile|finish(?:es)?)\b", re.I)}
_BASE_LABEL = re.compile(r"(base|cove|\bB\d|TB-?\d|RB-?\d|FTB)", re.I)
_TRANSITION_LABEL = re.compile(r"(transition|threshold|reducer|TRN|TR-?\d)", re.I)
_WALL_LABEL = re.compile(r"(wall\s*tile|\bWT-?\d)", re.I)


def _strip_price_mentions(message: str) -> str:
    """The message with each "<CODE> <stated price/pack/waste>" mention removed, so what is left names only the finishes
    the person asked to re-measure."""
    out = message
    for x in stated_changes.read(message):
        at = out.find(x["text"])
        if at < 0:
            continue
        head = out[:at]
        # what the price is for: up to three words back to the last punctuation ("FT-1 ", "wall tile ", "tile base at ")
        cut = re.search(r"(?:[A-Za-z][\w\-]*\s+){0,2}[A-Za-z][\w\-]*\s*[:=]?\s*(?:at|to|is|@)?\s*$", head)
        start = cut.start() if cut else at
        out = out[:start] + " " + out[at + len(x["text"]):]
    return out


def classify(changes: list[dict], message: str) -> list[dict]:
    """Each change with ``asked``: requested | implied | unrequested (see the module note)."""
    named = codes(message)
    # a finish named only beside a price ("WT-2 $4.00/SF") asks for a price, not a re-measure (live 2026-11-06,
    # Coffee Shop run B: a pricing message re-drew WT-2 139 -> 79.5 SF and the change list called it asked)
    qty_named = codes(_strip_price_mentions(message or ""))
    words = norm(message)
    # ...and a condition labelled by its tag alone ("WT-2") is not named by that price either (an elevation face's
    # condition: live 2026-11-06, the pricing turn's WT-2 re-draw was listed as asked through its label)
    qty_words = norm(_strip_price_mentions(message or ""))
    room_work = bool(_ROOM_WORK.search(message or ""))
    stated = stated_changes.read(message or "")
    price_work = bool(stated) or bool(_PRICE_WORDS.search(message or ""))

    def names(ch) -> bool:
        tag = norm(ch.get("tag"))
        if tag and tag in (qty_named if ch.get("kind") == "quantity" else named):
            return True
        label = norm(ch.get("label"))
        return len(label) >= 3 and label in (qty_words if ch.get("kind") == "quantity" else words)

    # a finish named by its kind, not its code ("redo the base", "the wall tile"): live 2026-11-06, Coffee Shop run B,
    # "Redo the base so it follows both floor zones" listed the base it re-did as "not asked for"
    kinds = {k for k, rx in _KIND_WORDS.items() if rx.search(_strip_price_mentions(message or ""))}

    def names_kind(ch) -> bool:
        roles = set(ch.get("roles") or [])
        text = f"{ch.get('label') or ''} {ch.get('tag') or ''}"
        return (("base" in kinds and "linear" in roles and _BASE_LABEL.search(text) is not None)
                or ("transition" in kinds and "linear" in roles and _TRANSITION_LABEL.search(text) is not None)
                or ("wall" in kinds and bool(roles & {"wall_area", "wall"}))
                or ("wall" in kinds and _WALL_LABEL.search(text) is not None))

    broad = not named and not kinds and not any(names(ch) for ch in changes)
    qty_tags = {norm(ch.get("tag")) for ch in changes if ch["kind"] == "quantity" and ch.get("tag")}
    floor_sheets = {sh for ch in changes if ch["kind"] == "quantity" and "floor_area" in (ch.get("roles") or [])
                    for sh in ch.get("sheets") or []}
    out = []
    for ch in changes:
        if broad or names(ch) or names_kind(ch):
            asked = "requested"
        elif ch["kind"] == "bid_total":
            asked = "implied"     # the sum of the lines; each line is classified on its own
        elif ch["kind"] == "estimate_line" and (norm(ch.get("tag")) in qty_tags or price_work):
            asked = "implied"     # the price follows its quantity, or a stated price moved it
        elif ch["kind"] == "quantity" and room_work and "floor_area" in (ch.get("roles") or []):
            asked = "implied"     # room work moves the floor areas around the room asked about
        elif (ch["kind"] == "quantity" and room_work and "linear" in (ch.get("roles") or [])
              and set(ch.get("sheets") or []) & floor_sheets):
            asked = "implied"     # and the base that follows a floor this turn re-cut on that sheet; base that moved
            #                       with no floor change (live 2026-11-05: FTB-2 79 -> 159 LF) is unrequested
        else:
            asked = "unrequested"
        out.append({**ch, "asked": asked})
    # a quantity the turn derived from what was asked is still implied, but a change on an unnamed estimate line whose
    # quantity was itself unrequested is unrequested too
    unasked_tags = {norm(c.get("tag")) for c in out if c["kind"] == "quantity" and c["asked"] == "unrequested"}
    for c in out:
        if c["kind"] == "estimate_line" and c["asked"] == "implied" and norm(c.get("tag")) in unasked_tags:
            c["asked"] = "unrequested"
    return out


def _clauses(message: str) -> list[str]:
    """The message cut at sentences, list markers, semicolons, commas and "and / then / also"; a piece with no verb of
    its own ("FT-2 and FT-3 to LVT" after "set FT-1,") belongs to the piece before it in the SAME sentence (live
    2026-11-06: "Deduct the 108 door. WT-2 looks low: check every elevation…" merged two asks into one)."""
    return [c for _i, c in _clauses_by_sentence(message)]


def _clauses_by_sentence(message: str) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    sentences = re.split(r"[;\n]+|(?<=[^\d])[.!?](?=\s|$)|(?:^|\s)\(?\d{1,2}[.)]\s+", message or "")
    for si, sentence in enumerate(sentences):
        first = True
        for p in re.split(r",\s*|:\s+|\s+(?:and|then|also|plus)\s+", sentence or "", flags=re.I):
            p = re.sub(r"^(?:and|then|also|plus)\s+", "", " ".join((p or "").split()), flags=re.I)
            if not p:
                continue
            if not first and out and out[-1][0] == si and not _ACTION.search(p):
                out[-1] = (si, out[-1][1] + ", " + p)
            elif first and out and out[-1][0] == si:
                out.append((si, p))
            else:
                out.append((si, p))
            first = False
    # a leading verbless piece of a sentence ("WT-2 looks low") joins the next piece of that sentence
    merged: list[tuple[int, str]] = []
    for si, p in out:
        if merged and merged[-1][0] == si and not _ACTION.search(merged[-1][1]):
            merged[-1] = (si, merged[-1][1] + ": " + p)
        else:
            merged.append((si, p))
    return merged


# What a clause has to look like to ask for something. A statement of fact or context names finishes and rooms and can hold
# an action word ("The elevations PUT the tile at 4'-0\" on the restroom walls", "I ADDED a Flooring work package") but
# asks for nothing; listing it as NOT DONE told the person a request failed (live 2026-11-08, Proof 2: "Done 1 of 2
# things you asked; not done: The elevations put the tile at 4'-0\"..."). An ask leads with its verb (after "please",
# "now", "can you", "go ahead and"...), or carries a want / need / should, or says please.
_ASK_FILLER = re.compile(
    r"^(?:(?:please|pls|ok(?:ay)?|yes|yeah|yep|no|now|also|so|and|then|just|still|next|first|finally|again|instead|"
    r"go\s+ahead\s+and|can\s+you|could\s+you|would\s+you|will\s+you|can\s+we|could\s+we|let'?s|let\s+us|"
    r"i\s+need\s+you\s+to|i\s+want\s+you\s+to|i'?d\s+like\s+you\s+to|make\s+sure\s+(?:to|you)|"
    r"don'?t\s+forget\s+to|remember\s+to|try\s+to)\b[,!]?\s*)+", re.I)
_ASK_LEAD = re.compile(r"(?:re-?)?(?:add|split|change|set|fix|remove|delete|drop|trace|measure|cut|move|make|use|put|"
                       r"carry|deduct|subtract|exclude|check|verify|find|redraw|include|do|take|get|pull|read|correct|"
                       r"update|price|apply|follow|assign|tag|mark|count|run|extend|shorten|close|merge|keep|dismiss|"
                       r"derive|finish|export|replace|switch|draw|send|show|book|treat|swap|rename|label|open|redo|"
                       r"rerun|re-run|recount|review|calculate|compute|total|list|give|break|separate|combine|flip|"
                       r"rotate|clip|trim|snap|align|stop|undo|revert|withdraw|accept|reject|start|continue|complete)\b",
                       re.I)
_ASK_MODAL = re.compile(r"\b(?:please|should|shall|must|need(?:s)?\s+(?:to|a|an|the|its|their|it|them|base|tile|\w+-?\d)|"
                        r"have\s+to|has\s+to|want(?:s)?\s+(?:to|the|a|an|it|them|\w+-?\d)|i'?d\s+like|would\s+like|"
                        r"ought\s+to|is\s+missing|are\s+missing|still\s+missing)\b", re.I)


def is_ask(clause: str) -> bool:
    """A clause that asks for a change: it leads with its verb (after fillers like "please", "can you", "go ahead and"),
    or it wants / needs / should something. "The elevations put the tile at 4'-0\" on the walls", "I added a Flooring
    package", "Kept everything" and "PBT-1 is a typo for PTB-1" state facts: not asks. A piece joined after a verbless
    lead ("WT-2 looks low: check every elevation") is judged by its own lead."""
    for piece in re.split(r":\s+|\s+[-–—]\s+", clause or ""):
        p = _ASK_FILLER.sub("", " ".join((piece or "").split()).lstrip("([\"'"))
        if _ASK_LEAD.match(p) or _ASK_MODAL.search(piece or ""):
            return True
    return False


def requested_items(message: str) -> list[dict]:
    """The distinct changes one message asks for: every stated price / pack / waste, and every clause with an action
    that names a finish or a room. [{kind, text, codes, rooms, value?}]. A question asks for none."""
    text = message or ""
    if not text.strip() or text.rstrip().endswith("?"):
        return []
    items = []
    for x in stated_changes.read(text):
        at = text.find(x["text"])
        window = text[max(0, at - 40):at] if at >= 0 else ""
        near = codes(re.split(r"[;,\n]|\.\s", window)[-1]) if window else set()
        items.append({"kind": x["kind"], "text": x["text"], "value": x["value"], "codes": sorted(near), "rooms": []})
    priced_spans = [x["text"] for x in items]
    last_codes: dict[int, set] = {}
    for si, clause in _clauses_by_sentence(text):
        if not _ACTION.search(clause) or not is_ask(clause):
            continue
        cl = clause
        for span in priced_spans:
            cl = cl.replace(span, " ")
        if priced_spans and cl != clause and not _WORK_VERB.search(cl):
            continue      # the clause only states a price already listed ("use $2.10 on FT-1")
        cs = codes(cl)
        rooms = sorted({(m.group(1) or m.group(2) or "").lower() for m in _ROOM_REF.finditer(cl)} - {""})
        if not cs and not rooms and last_codes.get(si):
            cs = set(last_codes[si])      # "…where WT-2 is tagged and add all the runs": the runs are WT-2's
        if cs:
            last_codes[si] = cs
        if not cs and not rooms:
            continue
        prev = items[-1] if items else None
        if prev and prev.get("_si") == si and prev["kind"] == "change" and prev["codes"] == sorted(cs) and not rooms:
            prev["text"] = (prev["text"] + ", " + clause)[:160]      # one ask in two pieces of one sentence
            continue
        items.append({"kind": "change", "text": clause[:160], "codes": sorted(cs), "rooms": rooms, "_si": si})
    for it in items:
        it.pop("_si", None)
    return items


def _carried(item: dict, actions: list[dict]) -> bool:
    for a in actions or []:
        if a.get("tool") in ("propose_estimate_changes", "propose_price_edit") and (a.get("link") or {}).get("kind") == "approval":
            if item["text"] in (a.get("carried") or []):
                return True
    return False


def _stored(item: dict, actions: list[dict]) -> bool:
    """A price request that RAN this turn saved the item (assistant.py marks what it carried as ``stored``)."""
    return any(a.get("tool") in ("propose_estimate_changes", "propose_price_edit") and item["text"] in (a.get("stored") or [])
               for a in actions or [])


def cards(actions: list[dict]) -> list[dict]:
    """The approval cards a turn raised: [{approval_id, tool, tags (normalized finish tags it changes), carried}]."""
    out = []
    for a in actions or []:
        link = a.get("link") if isinstance(a, dict) else None
        if isinstance(link, dict) and link.get("kind") == "approval" and link.get("approval_id"):
            out.append({"approval_id": str(link["approval_id"]), "tool": a.get("tool") or "",
                        "tags": {norm(t) for t in a.get("card_tags") or [] if t}, "carried": list(a.get("carried") or [])})
    return out


def card_of(item: dict, raised: list[dict]) -> str:
    """The approval card that carries one requested item ("" for none): a stated price the card carries, or an ask whose
    finish the card changes (a shape keep / delete, a quantity, a coverage)."""
    for c in raised:
        if item["text"] in c["carried"]:
            return c["approval_id"]
    if item["kind"] in STATED_KINDS:
        return ""
    for c in raised:
        if c["tool"] not in ("propose_price_edit", "propose_estimate_changes") and set(item["codes"]) & c["tags"]:
            return c["approval_id"]
    return ""


def after_approval(checked: list[dict]) -> list[str]:
    """The asks a turn that raised a card left for after its approval: not done and on no card. The panel carries on
    with these once the person has decided every card (live 2026-11-06: "Approve it and I'll carry on with the rest",
    then nothing carried on, three times)."""
    return [i["text"] for i in checked if i["status"] != "done" and not i.get("card")]


def check_requested(items: list[dict], changes: list[dict], actions: list[dict]) -> list[dict]:
    """Each requested item: done | awaiting_approval | not_done, with the reason; ``card`` names the approval card that
    carries one ("" when it waits for the turn to carry on after the approval)."""
    out = []
    raised = cards(actions)
    waiting = bool(raised)
    for item in items:
        mine = [c for c in changes if c["kind"] != "bid_total" and
                (norm(c.get("tag")) in set(item["codes"]) or (not item["codes"] and item.get("rooms") and c["kind"] == "quantity"))]
        if item["kind"] in ("price", "container", "pieces_per_lf", "waste"):
            value = float(item["value"])
            hit = [c for c in changes if c["kind"] == "estimate_line" and c.get("unit_price_after") is not None
                   and (not item["codes"] or norm(c.get("tag")) in set(item["codes"]))
                   and (abs(float(c["unit_price_after"]) - value) <= 1e-6 * max(1, value)
                        or (item["kind"] != "price" and _moved(c.get("qty_before"), c.get("qty_after"))))]
            if hit:
                out.append({**item, "status": "done", "reason": "on " + ", ".join(sorted({c["label"] for c in hit}))[:200]})
            elif _stored(item, actions):
                out.append({**item, "status": "done", "reason": "saved this turn"})
            elif _carried(item, actions):
                out.append({**item, "status": "awaiting_approval", "card": card_of(item, raised),
                            "reason": "on the approval card; nothing is saved until you approve it"})
            else:
                out.append({**item, "status": "not_done", "reason": "no change this turn carries it" +
                            ("; the approval card raised leaves it out" if waiting else "")})
            continue
        if mine and not item["codes"] and item.get("rooms"):
            # a room-only ask ("deduct the 108 door"): quantities moving elsewhere do not show it was done (live
            # 2026-11-06: marked DONE on a WT-2 change while the reply said the door was not deducted)
            hit = [c for c in mine if any(r.lower() in str(c.get("label") or "").lower()
                                          or r.lower() in " ".join(c.get("rooms") or []).lower() for r in item["rooms"])]
            if hit:
                out.append({**item, "status": "done", "reason": "; ".join(fmt_change(c) for c in hit[:3])})
            else:
                out.append({**item, "status": "not_done", "reason": "no change this turn names " + ", ".join(item["rooms"])})
        elif mine:
            out.append({**item, "status": "done", "reason": "; ".join(fmt_change(c) for c in mine[:3])})
        elif waiting and card_of(item, raised):
            out.append({**item, "status": "awaiting_approval", "card": card_of(item, raised),
                        "reason": "on the approval card; nothing is saved until you approve it"})
        elif waiting:
            out.append({**item, "status": "awaiting_approval", "card": "",
                        "reason": "carries on after you decide the approval card raised this turn"})
        else:
            what = ", ".join(item["codes"] or item["rooms"])
            out.append({**item, "status": "not_done", "reason": f"nothing on {what} changed this turn"})
    return out


# ── duplicates ────────────────────────────────────────────────────────────────────────────────────────────────────

def duplicates(ann: dict, new_ids, sheets: dict | None = None) -> list[dict]:
    """Same-condition shapes ADDED this turn on top of one already there (or of each other): two copies of one room or
    one base run. Grouped by condition and sheet: [{condition_id, label, sheet_id, pairs, shape_ids, quantity, unit}]."""
    new = {str(i) for i in new_ids or []}
    if not new:
        return []
    import overlap_guard
    shapes = [s for s in (ann or {}).get("shapes") or [] if _live(s)]
    conds = {c.get("id"): c for c in (ann or {}).get("conditions") or [] if isinstance(c, dict)}
    try:
        pairs = overlap_guard.find_overlaps(shapes, list(conds.values()), sheets or {}, only=sorted(new))
    except Exception:   # noqa: BLE001 - unreadable geometry is not a duplicate
        log.info("turn ledger: overlap check failed", exc_info=True)
        return []
    groups: dict = {}
    for p in pairs:
        if p.get("reason") != "same_condition":
            continue
        cid = (p.get("newer") or {}).get("condition_id")
        sheet = (p.get("region") or {}).get("sheet_id") or (p.get("newer") or {}).get("sheet_id")
        g = groups.setdefault((cid, sheet), {"condition_id": cid, "label": condition_label(conds.get(cid), str(cid)),
                                             "sheet_id": sheet, "pairs": 0, "shape_ids": [], "quantity": 0.0,
                                             "unit": p.get("unit") or ""})
        g["pairs"] += 1
        g["quantity"] = round(g["quantity"] + float(p.get("quantity") or 0), 2)
        for ref in (p.get("older"), p.get("newer")):
            sid = (ref or {}).get("shape_id")
            if sid and sid not in g["shape_ids"]:
                g["shape_ids"].append(sid)
    return list(groups.values())


# ── the reply ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _q(v) -> str:
    if v is None:
        return "unpriced"
    v = float(v)
    return f"{v:,.0f}" if abs(v) >= 100 else f"{v:,.2f}".rstrip("0").rstrip(".")


def _money(v) -> str:
    return "unpriced" if v is None else f"${float(v):,.2f}"


def fmt_change(c: dict) -> str:
    if c["kind"] == "quantity":
        if c.get("new"):
            return f"{c['label']} new: {_q(c['after'])} {c['unit']}"
        if c.get("removed"):
            return f"{c['label']} removed (was {_q(c['before'])} {c['unit']})"
        extra = ""
        if c.get("shapes_before") != c.get("shapes_after") and not _moved(c["before"], c["after"]):
            extra = f" ({c['shapes_before']} -> {c['shapes_after']} shapes)"
        return f"{c['label']} {_q(c['before'])} -> {_q(c['after'])} {c['unit']}{extra}"
    if c["kind"] == "estimate_line":
        if _moved(c.get("unit_price_before"), c.get("unit_price_after")) and c.get("unit_price_after") is not None:
            return (f"{c['label']} rate {_money(c.get('unit_price_before'))} -> {_money(c.get('unit_price_after'))}"
                    f"/{c.get('unit') or 'unit'} ({_money(c.get('before'))} -> {_money(c.get('after'))})")
        return f"{c['label']} {_money(c.get('before'))} -> {_money(c.get('after'))}"
    return f"{c['label']} {_money(c.get('before'))} -> {_money(c.get('after'))}"


def _variants(v) -> set[str]:
    if v is None:
        return set()
    v = float(v)
    out = {f"{v:,.0f}", f"{v:.0f}", f"{v:,.1f}", f"{v:.1f}", f"{v:,.2f}", f"{v:.2f}"}
    return {s for s in out if s not in ("0", "0.0", "0.00")}


def mentioned(change: dict, reply: str) -> bool:
    """The reply names the change: its finish, and its new figure (or "removed")."""
    text = reply or ""
    tag = norm(change.get("tag")) or norm(change.get("label"))
    if not tag or tag not in norm(text):
        return False
    if change.get("removed"):
        return bool(re.search(r"\b(remov|withdr|delet|gone|took\s+out|dropped)", text, re.I))
    return any(v in text for v in _variants(change.get("after")))


STATED_KINDS = ("price", "container", "pieces_per_lf", "waste")
# the reply telling the person their numbers are kept somewhere ("all fifteen are held; they land once accepted")
_HELD_CLAIM = re.compile(r"\b(held|hold(?:ing)?|kept|keep(?:ing)?|saved|stored|noted|recorded|on\s+file|remember(?:ed)?|"
                         r"(?:will|they'?ll|it'?ll)\s+(?:land|apply|be\s+applied|go\s+in))\b", re.I)


def unstored(message: str, changes: list[dict], actions: list[dict], only=None) -> list[dict]:
    """The prices / packs / waste the message states that no tool stored this turn: not on a changed estimate line, not
    saved by a request that ran, not on an approval card raised. ``only``: the asks this turn still had to do (a
    continuation after an approval: what the card saved is not this turn's to store)."""
    stated = [i for i in requested_items(message) if i["kind"] in STATED_KINDS
              and (only is None or i["text"] in only)
              # a bare dollar figure ("the budget is $50,000") is not a unit price someone expects kept
              and (i["kind"] != "price" or re.search(r"/|\bper\b|\ban?\s+\w", i["text"], re.I))]
    return [i for i in check_requested(stated, changes, actions) if i["status"] == "not_done"]


def held_line(items: list[dict], reply: str, *, listed: bool = False) -> str:
    """The plain statement for stated numbers nothing stored (live 2026-11-06: "All fifteen of your numbers are held;
    they land as soon as the takeoff is accepted" with no tool call that held them). ``listed``: the "not done" line
    already names them."""
    claim = " The reply above says they are kept; they are not." if _HELD_CLAIM.search(reply or "") else ""
    after = (" Ask for them to go on one approval card (before any shape is accepted they are saved on the conditions "
             "and price the lines once the takeoff is accepted).")
    if listed:
        return (f"Those {len(items)} stated number{'s were' if len(items) != 1 else ' was'} not stored: no tool saved "
                f"{'them' if len(items) != 1 else 'it'} this turn or put {'them' if len(items) != 1 else 'it'} on an "
                f"approval card, so nothing is holding them.{claim}{after}")
    shown = "; ".join(i["text"] for i in items[:MAX_NAMED * 2])
    more = f"; and {len(items) - MAX_NAMED * 2} more" if len(items) > MAX_NAMED * 2 else ""
    return (f"Not stored: {shown}{more}. No tool saved these numbers this turn or put them on an approval card, so "
            f"nothing is holding them.{claim}{after}")


def enforce(reply: str, changes: list[dict], dups: list[dict], checked: list[dict],
            not_stored: list[dict] | None = None) -> tuple[str, list[str]]:
    """The lines to add to the reply so nothing the turn did (or failed to do) is silent: (reply, added lines)."""
    lines = []
    quiet = [c for c in changes if c.get("asked") in ("unrequested", "implied") and c["kind"] != "bid_total"
             and not mentioned(c, reply)]
    qty_tags = {norm(c.get("tag")) for c in quiet if c["kind"] == "quantity"}
    quiet = [c for c in quiet if not (c["kind"] == "estimate_line" and norm(c.get("tag")) in qty_tags)]
    unasked = [c for c in quiet if c["asked"] == "unrequested"]
    implied = [c for c in quiet if c["asked"] == "implied"]
    if unasked:
        shown = "; ".join(fmt_change(c) for c in unasked[:MAX_NAMED])
        more = f"; and {len(unasked) - MAX_NAMED} more in the change list" if len(unasked) > MAX_NAMED else ""
        lines.append(f"Also changed this turn, which you did not ask for: {shown}{more}. Check these, or say undo.")
    if implied:
        shown = "; ".join(fmt_change(c) for c in implied[:MAX_NAMED])
        more = f"; and {len(implied) - MAX_NAMED} more in the change list" if len(implied) > MAX_NAMED else ""
        lines.append(f"Changed along with it: {shown}{more}.")
    if dups and not re.search(r"duplicat", reply or "", re.I):
        shown = "; ".join(f"{d['label']} on {d['sheet_id']}: {len(d['shape_ids'])} overlapping shapes ({d['pairs']} "
                          f"pair{'s' if d['pairs'] != 1 else ''}, {_q(d['quantity'])} {d['unit']} counted twice)"
                          for d in dups[:MAX_NAMED])
        lines.append(f"Duplicate shapes added this turn: {shown}. Remove the extra copies before accepting.")
    dropped = [i for i in checked if i["status"] == "not_done"]
    listed = set()
    if dropped and len(checked) >= 2:
        done = sum(1 for i in checked if i["status"] != "not_done")
        shown = "; ".join(f"{i['text']} ({i['reason']})" for i in dropped[:MAX_NAMED])
        lines.append(f"Done {done} of {len(checked)} things you asked; not done: {shown}.")
        listed = {i["text"] for i in dropped[:MAX_NAMED]}
    if not_stored:
        lines.append(held_line(not_stored, reply, listed=all(i["text"] in listed for i in not_stored)))
    if not lines:
        return reply, []
    text = (reply or "").rstrip()
    return (text + "\n\n" if text else "") + "\n\n".join(lines), lines


def _public(c: dict) -> dict:
    return {k: v for k, v in c.items() if k not in ("roles", "sheets", "key")} | {"text": fmt_change(c)}


def _card_tags(actions: list[dict], ann: dict) -> list[dict]:
    """The actions, with a shape-review card's finish tags read off the shapes it names (``card_shapes``)."""
    if not any(a.get("card_shapes") for a in actions or [] if isinstance(a, dict)):
        return actions
    conds = {c.get("id"): c for c in (ann or {}).get("conditions") or [] if isinstance(c, dict)}
    tag_of = {}
    for s in (ann or {}).get("shapes") or []:
        if isinstance(s, dict) and s.get("id"):
            cond = conds.get(s.get("condition_id")) or {}
            tag_of[str(s["id"])] = str(cond.get("finish_tag") or cond.get("tag") or "")
    out = []
    for a in actions:
        if isinstance(a, dict) and a.get("card_shapes"):
            a = {**a, "card_tags": sorted({*(a.get("card_tags") or []), *(tag_of.get(str(i), "") for i in a["card_shapes"])} - {""})}
        out.append(a)
    return out


MAX_CHAIN = 4        # approvals one request carries on through (each continuation can raise the next card)
_CONTINUE_ASK = re.compile(r"^\s*continue the approved request\.?\s*$", re.I)


def finish(before: dict | None, after: dict | None, message: str, reply: str, actions: list[dict], *,
           sheets: dict | None = None, continues: dict | None = None) -> tuple[str, dict | None]:
    """The turn's ledger and its reply: (reply with any lines it must carry, {"changes", "duplicates", "requested",
    "added_to_reply"}) or (reply, None) when either snapshot is missing.

    ``continues``: this turn carries on a request after an approval ({ask, left, depth}, see ``continuation``): its
    asks are what was left of that request, judged against the person's own words, never "Continue the approved
    request." When the turn raises a card and leaves asks for after it, ``after_approval`` lists them: the panel carries
    on once every card is decided."""
    if before is None or after is None:
        return reply, None
    if continues:
        message = str(continues.get("ask") or message or "")
    changes = classify(diff(before, after), message)
    new_ids = set(after.get("shape_ids") or []) - set(before.get("shape_ids") or [])
    dups = duplicates(after.get("_ann") or {}, new_ids, sheets) if new_ids else []
    actions = _card_tags(actions, after.get("_ann") or {})
    items = requested_items(message)
    only = None
    if continues:
        only = set(continues.get("left") or [])
        items = [i for i in items if i["text"] in only]
    checked = check_requested(items, changes, actions) if len(items) >= 2 or (continues and items) else []
    not_stored = unstored(message, changes, actions, only=only)
    reply, added = enforce(reply, changes, dups, checked, not_stored)
    ledger = {"changes": [_public(c) for c in changes], "duplicates": dups,
              "requested": [{**{k: i[k] for k in ("kind", "text", "status", "reason")},
                             **({"card": i["card"]} if i.get("card") else {})} for i in checked],
              "added_to_reply": added}
    depth = int((continues or {}).get("depth") or 0)
    if continues:
        ledger["continues"] = {"ask": message[:2000], "depth": depth}
    rest = after_approval(checked) if cards(actions) else []
    if rest and depth < MAX_CHAIN:
        ledger["after_approval"] = rest
    if not_stored:
        ledger["not_stored"] = [i["text"] for i in not_stored]
    if changes or dups or checked or not_stored:
        log.info("turn ledger: %d change(s) (%d unrequested), %d duplicate group(s), %d/%d requested done",
                 len(changes), sum(c["asked"] == "unrequested" for c in changes), len(dups),
                 sum(i["status"] != "not_done" for i in checked), len(checked))
    return reply, ledger


def continuation(turns: list[dict], approval_id: str, states: dict | None = None) -> dict | None:
    """What is left of a request after the person decided its approval card(s): {turn_id, ask, cards, left, declined,
    waiting, depth} for the saved turn that raised ``approval_id``, or None.

    ``ask`` is the person's own message (a continuation's turn carries it on, so a chain of cards keeps it);
    ``left`` the asks that turn did not do and no card carries; ``declined`` the ones on a card the person declined;
    ``waiting`` the ones on a card not decided yet. What is done, or saved by an approved card, is never redone.
    ``states``: approval_id -> state (pending | approved | committed | declined)."""
    states = states or {}
    turns = [t for t in turns or [] if isinstance(t, dict)]
    for at in range(len(turns) - 1, -1, -1):
        t = turns[at]
        ids = [str(a["link"]["approval_id"]) for a in t.get("actions") or []
               if isinstance(a, dict) and isinstance(a.get("link"), dict) and a["link"].get("kind") == "approval"
               and a["link"].get("approval_id")]
        if approval_id not in ids:
            continue
        ledger = t.get("changes") if isinstance(t.get("changes"), dict) else {}
        origin = ledger.get("continues") if isinstance(ledger.get("continues"), dict) else {}
        ask = str(origin.get("ask") or t.get("ask") or "")
        if _CONTINUE_ASK.match(ask):
            ask = next((str(x.get("ask") or "") for x in reversed(turns[:at])
                        if str(x.get("ask") or "").strip() and not _CONTINUE_ASK.match(str(x.get("ask") or ""))), "")
        left, declined, waiting = [], [], []
        for r in ledger.get("requested") or []:
            if not isinstance(r, dict) or not r.get("text") or r.get("status") == "done":
                continue
            card = str(r.get("card") or "")
            if not card:
                left.append(str(r["text"]))
            elif states.get(card) == "declined":
                declined.append(str(r["text"]))
            elif states.get(card) not in ("approved", "committed"):
                waiting.append(str(r["text"]))
        return {"turn_id": str(t.get("id") or ""), "ask": ask, "cards": ids, "left": left, "declined": declined,
                "waiting": waiting, "depth": int(origin.get("depth") or 0) + 1}
    return None
