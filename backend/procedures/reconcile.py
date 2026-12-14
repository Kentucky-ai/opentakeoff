"""Step 7: what the documents name against what was measured.

  rows_without_quantity   a scope code used on the selected sheets (or by their rooms) with nothing booked to it
  quantity_without_row    booked quantities whose code no schedule row or legend defines (the tool's own category)
  rooms_without_finish    rooms on the selected sheets the record gives no code of this trade
  printed_vs_measured     a room's printed area against what was measured (over 5 % and 10 SF apart)
  schedule_qty            a schedule's QTY column against the count booked to its mark"""
from __future__ import annotations

import re

PRINTED_TOL_SHARE = 0.05
PRINTED_TOL_SF = 10.0


def _qty_cell(row: dict) -> float | None:
    for col, v in ((row.get("facts") or {}).get("cells") or {}).items():
        if re.search(r"\bQTY\b|\bQUANTITY\b|\bNO\.?\s*REQ|\bCOUNT\b", str(col), re.I):
            m = re.search(r"\d+", str(v or ""))
            if m:
                return float(m.group())
    return None


def _all_matched(run, condition_id: str, matched: set) -> bool:
    labels = [str(it.get("label") or "") for it in run.items if it.get("condition_id") == condition_id]
    return bool(labels) and all(x in matched for x in labels)


def reconcile(run, q: dict) -> dict:
    spec = run.spec
    booked_codes: dict = {}
    for it in run.items:
        a = it.get("assignment") or {}
        if a.get("status") == "booked" and a.get("code_id"):
            booked_codes.setdefault(a["code_id"], 0.0)
            booked_codes[a["code_id"]] += float(next(iter((it.get("qty") or {"ea": 1}).values()), 0) or 0)
    out = {}
    sheets = set(run.sheets)
    if "rows_without_quantity" in spec.reconcile:
        rows = []
        for c in run.scope_codes():
            used_here = bool(c["sheets"] & sheets) or bool(c.get("rooms_here"))
            if c["id"] not in booked_codes and (used_here or not sheets):
                rows.append({"code": c["label"], "code_id": c["id"], "why": (
                    "used on " + ", ".join(sorted(run.record.sheet_label(s) for s in c["sheets"] & sheets))
                    if c["sheets"] & sheets else f"given to {len(c.get('rooms_here') or [])} room(s) on these sheets"
                    if c.get("rooms_here") else "defined in the documents") + ", nothing measured for it"})
        out["rows_without_quantity"] = rows
    matched = set(getattr(run, "schedule_matched_marks", None) or ())
    if matched:
        counts = [it for it in run.items if it.get("kind") == "count"
                  and (it.get("assignment") or {}).get("status") == "booked"]
        run.schedule_matched = {"matched": sum(str(it.get("label") or "") in matched for it in counts),
                                   "of": len(counts)}
    if "quantity_without_row" in spec.reconcile:
        rows = []
        for r in q["rows"]:
            if not r.get("code_id") and matched and r.get("condition_id") and _all_matched(run, r["condition_id"], matched):
                continue        # the tool's own condition for doors it matched to their schedule rows
            if not r.get("code_id"):
                rows.append({"condition": r.get("code"), "condition_id": r.get("condition_id"), "qty": r["qty"],
                             "unit": r["unit"], "why": "no schedule row or legend entry defines it"})
            elif not run.record.code_rows(r["code_id"]) and not run.record.code_legends(r["code_id"]):
                rows.append({"code": r.get("code"), "qty": r["qty"], "unit": r["unit"],
                             "why": "the code is printed but no schedule row or legend defines it"})
        out["quantity_without_row"] = rows
    if "rooms_without_finish" in spec.reconcile:
        rows = []
        for s in run.sheets:
            for room, b in run.record.rooms_on(s):
                if not run.record.room_codes(room["id"], spec.families):
                    rows.append({"room": room["key"], "sheet_id": s, "at": b,
                                 "why": f"no {spec.label} code for this room in the schedule or on the plan"})
        seen, uniq = set(), []
        for r in rows:
            if r["room"] not in seen:
                seen.add(r["room"])
                uniq.append(r)
        out["rooms_without_finish"] = uniq
    if "printed_vs_measured" in spec.reconcile:
        rows = []
        measured: dict = {}
        for it in run.items:
            if it["kind"] == "area" and (it.get("assignment") or {}).get("status") == "booked":
                for room in it.get("rooms") or []:
                    measured.setdefault(room, 0.0)
                    measured[room] += float((it.get("qty") or {}).get("sf") or 0) / max(1, len(it.get("rooms") or []))
        for room_key, sf in measured.items():
            room = run.record.get(f"room:{room_key}") or {}
            printed = ((room.get("facts") or {}).get("area_printed") or {}).get("value")
            if printed and abs(printed - sf) > max(PRINTED_TOL_SF, PRINTED_TOL_SHARE * printed):
                rows.append({"room": room_key, "printed_sf": printed, "measured_sf": round(sf, 1),
                             "why": f"printed {printed:,.0f} SF, measured {sf:,.0f} SF"})
        out["printed_vs_measured"] = rows
    if "schedule_qty" in spec.reconcile:
        rows = []
        counted: dict = {}
        for it in run.items:
            a = it.get("assignment") or {}
            if it["kind"] == "count" and a.get("status") == "booked" and a.get("code_id"):
                counted[a["code_id"]] = counted.get(a["code_id"], 0) + float((it.get("qty") or {}).get("ea") or 1)
        for c in run.scope_codes():
            want = next((v for v in (_qty_cell(r) for r in run.record.code_rows(c["id"])) if v is not None), None)
            if want is not None and counted.get(c["id"], 0) != want:
                rows.append({"code": c["label"], "schedule_qty": want, "counted": counted.get(c["id"], 0),
                             "why": f"the schedule says {want:g}, {counted.get(c['id'], 0):g} counted on the plans"})
        out["schedule_qty"] = rows
    return out
