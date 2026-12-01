"""One door tag, split into the trades that price it. Deterministic, no model call.

Why (owner 2026-10-29, after a post on why Division 8 is the takeoff estimators dread: "One door tag on a plan turns
into 15-25 priced items across 3-5 trades"): the doors takeoff already reads each opening's leaf, frame, rating, glazing,
finishes and hardware set, but it handed them back as one list. An estimator buys them from different people: the
door/frame supplier, the hardware supplier, the glazier, the painter, the electrician and the access-control contractor.

Every line comes from what the documents state for that opening: the door schedule row and the hardware set's printed
items. A line is put under a trade only by what it says ("ELECTRIC STRIKE", "BY SECURITY CONTRACT", "PAINT P-03"); a
finish that names no paint stays with the door and frame, and nothing a sheet does not state is added.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

FRAMES = "Doors & frames (08 11 / 08 14)"
HARDWARE = "Door hardware (08 71 00)"
GLAZING = "Glazing (08 80 00)"
PAINT = "Painting (09 91 00)"
ELECTRICAL = "Electrical (Div 26)"
ACCESS = "Access control (Div 28)"
OTHERS = "By others (named on the drawings)"
TRADES = (FRAMES, HARDWARE, GLAZING, PAINT, ELECTRICAL, ACCESS, OTHERS)

# a hardware line the set says someone else furnishes
_BY_OTHERS = re.compile(r"\bBY\s+(?:OTHERS|OWNER|SECURITY|G\.?C\.?|TENANT|ELECTRICAL|E\.?C\.?)\b|\bN\.?I\.?C\.?\b|\bOFOI\b", re.I)
# access control proper: a reader, a controller, the access system itself
_ACCESS = re.compile(r"\bCARD\s*READER|\bACCESS\s*CONTROL|\bCONTROLLED\s*ACCESS|\bKEYPAD|\bPROX(?:IMITY)?\s*READER"
                     r"|\bINTERCOM", re.I)
# electrified hardware: the hardware supplier furnishes it, and it needs power and wiring at the opening
_WIRED = re.compile(r"\bELEC(?:TRIC|TRIFIED|\.)?\s*(?:STRIKE|LOCK|LATCH|EXIT|HINGE|MORTISE|RIM)|\bE-?STRIKE\b"
                    r"|\bPOWER\s*(?:TRANSFER|SUPPLY)|\bEPT\b|\bMAG(?:NETIC)?\s*LOCK|\bELECTROMAGNETIC"
                    r"|\b(?:AUTO(?:MATIC)?|POWER)\s*(?:DOOR\s*)?OPERATOR|\bDOOR\s*POSITION\s*SWITCH|\bD\.?P\.?S\.?\b"
                    r"|\bREQUEST\s*TO\s*EXIT|\bR\.?E\.?X\.?\b|\bACTUATOR|\bPUSH\s*PLATE\s*SWITCH|\bMAG(?:NETIC)?\s*HOLD",
                    re.I)
_GLASS = re.compile(r"\bGLASS\b|\bGLAZING\b", re.I)
_PAINT = re.compile(r"\bPAINT|\bPTD\b|\bP(?:T)?-?\d{1,2}[A-Z]?\b", re.I)
# a remark the schedule writes that is a hardware item ("ADA THRESHOLD") or door-shop work ("UNDERCUT DOOR SLAB")
_HW_REMARK = re.compile(r"\bTHRESHOLD|\bSWEEP|\bGASKET|\bWEATHER\s*STRIP|\bKICK\s*PLATE|\bVIEWER|\bCLOSER|\bHOLD\s*OPEN",
                        re.I)
_DOOR_REMARK = re.compile(r"\bUNDERCUT|\bSOLID\s*CORE|\bLOUVER|\bVISION\s*(?:PANEL|LITE|KIT)|\bLITE\s*KIT|\bLEAD\s*LINED", re.I)


def hardware_trade(item: str) -> tuple[str, bool]:
    """(trade, wired) for one hardware line as its set prints it."""
    if _BY_OTHERS.search(item):
        return OTHERS, False
    if _ACCESS.search(item):
        return ACCESS, False
    return HARDWARE, bool(_WIRED.search(item))


def opening_lines(row: dict, set_items: list[dict] | None) -> list[dict]:
    """The priced lines one opening carries, each {trade, item, qty, ref}. ``row``: {mark, leaf, frame, rating, glazing,
    finishes: {"door"|"frame": value}, remarks: [...], kept: ["door", "frame"], set}; ``set_items``: its hardware set's
    printed items ({item, qty}) or None when the set's contents are not on the drawings. qty None = the set prints none."""
    mark = row["mark"]
    out = []

    def add(trade, item, qty=1, ref=None):
        out.append({"trade": trade, "item": item, "qty": qty, "ref": ref or f"door schedule row {mark}"})

    kept = set(row.get("kept") or [])
    if "door" not in kept:
        add(FRAMES, "door leaf" + (f" ({row['leaf']})" if row.get("leaf") else ""))
    if "frame" not in kept:
        add(FRAMES, "frame" + (f" ({row['frame']})" if row.get("frame") else ""))
    if row.get("rating"):
        add(FRAMES, f"fire label, door and frame ({row['rating']})")
    if row.get("glazing"):
        add(GLAZING, f"glass ({row['glazing']})")
    for part, v in (row.get("finishes") or {}).items():
        if v and _PAINT.search(v):
            add(PAINT, f"paint {part} ({v})")
    wired = []
    for it in set_items or []:
        trade, w = hardware_trade(it["item"])
        if _GLASS.search(it["item"]) and trade == HARDWARE:
            trade = GLAZING
        add(trade, it["item"], it.get("qty"), f"hardware set {row.get('set')}")
        if w:
            wired.append(it["item"])
    for item in wired:
        add(ELECTRICAL, f"power and wiring to {item.lower()}", 1, f"hardware set {row.get('set')}")
    printed = {ln["item"].upper() for ln in out}
    for rem in row.get("remarks") or []:
        if rem.upper() in printed:
            continue                    # the set already prints it (a multifamily set's ADA THRESHOLD: set and remark)
        if _BY_OTHERS.search(rem):
            add(OTHERS, rem)
        elif _ACCESS.search(rem):
            add(ACCESS, rem)
        elif _HW_REMARK.search(rem):
            add(HARDWARE, rem)
        elif _DOOR_REMARK.search(rem):
            add(FRAMES, rem)
    return out


def split(rows: list[dict], sets_by_key: dict) -> dict:
    """Every opening's lines by trade, totalled over the job.

    -> {"trades": [{trade, lines: [{item, qty, unstated, openings}], openings}],
        "per_opening": {lines_min, lines_max, lines_median, trades_max},
        "example": {mark, lines: {trade: [{item, qty}]}}}   (the opening with the most lines, for the estimator to read)"""
    totals = defaultdict(lambda: defaultdict(lambda: {"qty": 0, "unstated": 0, "openings": 0}))
    openings_of = defaultdict(set)
    counts, best, trades_max = [], None, 0
    for i, r in enumerate(rows):     # an opening is a schedule row: a mark listed twice is two openings
        lines = opening_lines(r, (sets_by_key.get(r.get("set_key")) or {}).get("items") if r.get("set_key") else None)
        if not lines:
            continue
        counts.append(len(lines))
        trades = {ln["trade"] for ln in lines}
        trades_max = max(trades_max, len(trades))
        if best is None or (len(lines), len(trades)) > (len(best[1]), len({ln["trade"] for ln in best[1]})):
            best = (r["mark"], lines)
        for ln in lines:
            t = totals[ln["trade"]][ln["item"]]
            t["openings"] += 1
            if ln["qty"] is None:
                t["unstated"] += 1
            else:
                t["qty"] += ln["qty"]
            openings_of[ln["trade"]].add(i)
    trades = []
    for trade in TRADES:
        if trade not in totals:
            continue
        lines = [{"item": k, "qty": v["qty"] or None, "unstated": v["unstated"], "openings": v["openings"]}
                 for k, v in totals[trade].items()]
        lines.sort(key=lambda x: (-(x["qty"] or 0), -x["openings"], x["item"]))
        trades.append({"trade": trade, "openings": len(openings_of[trade]), "lines": lines})
    counts.sort()
    out = {"trades": trades}
    if counts:
        out["per_opening"] = {"lines_min": counts[0], "lines_max": counts[-1], "lines_median": counts[len(counts) // 2],
                              "trades_max": trades_max}
        by = defaultdict(list)
        for ln in best[1]:
            by[ln["trade"]].append({"item": ln["item"], "qty": ln["qty"]})
        out["example"] = {"mark": best[0], "lines": dict(by)}
    return out
