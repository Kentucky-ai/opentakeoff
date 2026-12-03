"""Step 6: units, deductions, slope, faces, laps, volume and waste in code (never the model's arithmetic), plus base
and transitions after floors and counts per room by point-in-polygon.

Every rule states its basis on the row it changes; a rule that lacks an input (no pitch, no thickness) states that
as unresolved and leaves the quantity on its measured basis, never a guessed factor."""
from __future__ import annotations

import math
import re


PITCH_RE = re.compile(r"\b(\d{1,2}(?:\.\d+)?)\s*(?::|/|IN)\s*12\b", re.I)
THICK_RE = re.compile(r"(\d{1,2}(?:\.\d+)?)\s*(?:\"|IN\b|INCH)", re.I)
DIM_RE = re.compile(r"(\d{1,2})\s*'\s*-?\s*(\d{1,2})?\s*\"?")
LAYERS_RE = re.compile(r"\b(\d)\s*LAYERS?\b|\b(DOUBLE|TWO)\s+LAYERS?\b", re.I)
FACES_RE = re.compile(r"\b(BOTH|EACH|2)\s+(SIDES?|FACES?)\b", re.I)
ONE_FACE_RE = re.compile(r"\b(ONE|1|SINGLE)\s+(SIDE|FACE)\b", re.I)


# ── pure math (tested directly) ─────────────────────────────────────────────

def slope_factor(rise: float, run: float = 12.0) -> float:
    """Surface over plan for a roof of rise:run (plan SF x this = surface SF)."""
    return math.sqrt(1.0 + (float(rise) / float(run)) ** 2)


def hip_valley_factor(rise: float, run: float = 12.0) -> float:
    """True length over plan length of a hip or valley between two equal pitches (its plan line runs at 45° to the
    eaves, so it rises rise/run per run*sqrt(2) of plan)."""
    p = float(rise) / float(run)
    return math.sqrt(1.0 + p * p / 2.0)


def edge_length(plan_lf: float, elevation_change_ft: float) -> float:
    return math.sqrt(float(plan_lf) ** 2 + float(elevation_change_ft) ** 2)


def lap_factor(width_in: float, lap_in: float) -> float:
    """Material over covered area for a roll or sheet of this width lapped by this much."""
    if not width_in or not lap_in or lap_in >= width_in:
        return 1.0
    return float(width_in) / (float(width_in) - float(lap_in))


def cubic_yards(sf: float, thickness_in: float) -> float:
    return float(sf) * float(thickness_in) / 12.0 / 27.0


def feet(text: str) -> float | None:
    m = DIM_RE.search(str(text or ""))
    if not m:
        return None
    return int(m.group(1)) + (int(m.group(2)) / 12.0 if m.group(2) else 0.0)


def pitch_of(*texts) -> float | None:
    for t in texts:
        m = PITCH_RE.search(str(t or ""))
        if m:
            return float(m.group(1))
    return None


def faces_of(text: str, default: int = 2) -> tuple[int, str]:
    if FACES_RE.search(text or ""):
        return 2, "the wall type says both sides"
    if ONE_FACE_RE.search(text or ""):
        return 1, "the wall type says one side"
    return int(default), f"no side count printed: {default} faces carried (a review item)"


def layers_of(text: str) -> int:
    m = LAYERS_RE.search(text or "")
    if not m:
        return 1
    return int(m.group(1)) if m.group(1) else 2


def counts_per_room(points: list[dict], rooms: list[dict]) -> dict:
    """{room: {code: n}} for count items (sheet_id, verts[[x, y]], code) inside room polygons (sheet_id, room,
    verts) by point-in-polygon; points in no room go under "(no room)"."""
    from shapely.geometry import Point, Polygon
    polys = []
    for r in rooms:
        try:
            polys.append((r["sheet_id"], r["room"], Polygon([tuple(v) for v in r["verts"]]).buffer(0)))
        except Exception:   # noqa: BLE001
            continue
    out: dict = {}
    for p in points:
        at = (p.get("verts") or [None])[0]
        if not at:
            continue
        pt = Point(at[0], at[1])
        room = next((name for sheet, name, poly in polys if sheet == p.get("sheet_id") and poly.contains(pt)), "(no room)")
        row = out.setdefault(room, {})
        row[p.get("code") or "?"] = row.get(p.get("code") or "?", 0) + 1
    return out


# ── the step ────────────────────────────────────────────────────────────────

def _unit(kind: str, qty: dict) -> tuple[str, float]:
    if kind == "count":
        return "EA", float(qty.get("ea") or 1)
    if kind == "linear":
        if "lf" in qty:
            return "LF", float(qty["lf"])
        return "SF", float(qty.get("sf") or 0)
    if "cy" in qty:
        return "CY", float(qty["cy"])
    return "SF", float(qty.get("sf") or 0)


def compute(run) -> dict:
    spec = run.spec
    rows: dict = {}
    unresolved, lines = [], []
    for it in run.items:
        a = it.get("assignment") or {}
        if a.get("status") != "booked":
            continue
        key = a.get("code_id") or a.get("condition_id") or it.get("condition_id") or a.get("condition_label")
        unit, q = _unit(it["kind"], it.get("qty") or {})
        if it.get("deduct"):
            q = -q                      # a cutout / hole is taken off its area, never added to it (Pass 2 sitework, run card showed 3,628 SF for a 191 SF strip)
        basis = []
        code_text = run.code_text(a.get("code_id")) if a.get("code_id") else ""
        if "slope" in spec.quantity and it["kind"] == "area":
            pitch = pitch_of(it.get("label"), it.get("condition_tag"), code_text) or spec.params.get("pitch")
            if pitch:
                f = slope_factor(pitch)
                q, basis = q * f, basis + [f"plan SF x {f:.4f} for a {pitch:g}:12 slope"]
            else:
                unresolved.append({"kind": "roof_pitch_missing", "item": it["id"],
                                   "why": "no roof pitch printed for this facet: plan SF carried, no slope factor"})
        if "hip_valley" in spec.quantity and it["kind"] == "linear":
            edge = (it.get("label") or it.get("condition_tag") or "").upper()
            pitch = pitch_of(it.get("label"), code_text) or spec.params.get("pitch")
            if pitch and re.search(r"\b(HIP|VALLEY)", edge):
                f = hip_valley_factor(pitch)
                q, basis = q * f, basis + [f"plan LF x {f:.4f} (hip/valley at {pitch:g}:12)"]
            elif pitch and "RAKE" in edge:
                f = slope_factor(pitch)
                q, basis = q * f, basis + [f"plan LF x {f:.4f} (rake at {pitch:g}:12)"]
        if "laps" in spec.quantity and it["kind"] == "area":
            f = lap_factor(spec.params.get("roll_width_in") or 0, spec.params.get("lap_in") or 0)
            if f != 1.0:
                q, basis = q * f, basis + [f"x {f:.4f} for laps"]
        if "both_faces" in spec.quantity and it["kind"] == "linear":
            faces, why = faces_of(code_text, spec.params.get("faces_default", 2))
            layers = layers_of(code_text)
            h = it.get("height_ft") or spec.params.get("height_ft")
            if h:
                board = float((it.get("qty") or {}).get("lf") or 0) * float(h) * faces * layers
                row = rows.setdefault((key, "SF board"), {"code_id": a.get("code_id"), "code": a.get("code"),
                                                          "condition_id": a.get("condition_id") or it.get("condition_id"),
                                                          "unit": "SF board", "qty": 0.0, "items": 0, "basis": []})
                row["qty"] += board
                row["items"] += 1
                b = f"LF x {float(h):g} ft x {faces} face(s) x {layers} layer(s) ({why})"
                if b not in row["basis"]:
                    row["basis"].append(b)
            else:
                unresolved.append({"kind": "wall_height_missing", "item": it["id"],
                                   "why": "no wall height in the documents: board SF not computed (LF carried)"})
        if "openings" in spec.quantity:
            d = (it.get("meta") or {}).get("derived") or {}
            if isinstance(d, dict) and d.get("gross_sf") and d.get("net_sf") is not None:
                basis.append(f"net of openings ({d['gross_sf']:.0f} SF gross)")
        if "trim_lf" in spec.quantity and it.get("via") == "painter_trim_takeoff" and it["kind"] != "area":
            basis.append("frames LF = 2 x height + width, from the door schedule (painter_trim_takeoff)")
        if "volume" in spec.quantity and it["kind"] == "area":
            t = spec.params.get("thickness_in")
            m = THICK_RE.search(code_text or "") or THICK_RE.search(it.get("label") or "")
            t = float(m.group(1)) if m else t
            if not t and it.get("condition_depth_ft"):
                t = float(it["condition_depth_ft"]) * 12          # the volume condition's own depth, when the documents print none
            if t:
                unit, q = "CY", cubic_yards(q, t)
                basis.append(f"SF x {t:g} in / 12 / 27")
            else:
                unresolved.append({"kind": "thickness_missing", "item": it["id"],
                                   "why": "no thickness or depth printed: SF carried, no volume"})
        if "schedule_area" in spec.quantity and it["kind"] == "count" and a.get("code_id"):
            w, h = run.row_dims(a["code_id"])
            if w and h:
                row = rows.setdefault((key, "SF"), {"code_id": a.get("code_id"), "code": a.get("code"),
                                                    "condition_id": a.get("condition_id"), "unit": "SF", "qty": 0.0,
                                                    "items": 0, "basis": [f"each {w:g} ft x {h:g} ft from its schedule row"]})
                row["qty"] += w * h
                row["items"] += 1
        row = rows.setdefault((key, unit), {"code_id": a.get("code_id"), "code": a.get("code") or a.get("condition_label"),
                                            "condition_id": a.get("condition_id") or it.get("condition_id"), "unit": unit,
                                            "qty": 0.0, "items": 0, "basis": []})
        row["qty"] += q
        row["items"] += 1
        for b in basis:
            if b not in row["basis"]:
                row["basis"].append(b)
    out = list(rows.values())
    for r in out:
        if "waste" in spec.quantity and r["unit"] in ("SF", "LF", "CY", "SF board"):
            pct, src = run.waste_pct(r.get("condition_id"))
            r["waste_pct"], r["waste_src"] = pct, src
            r["order_qty"] = round(r["qty"] * (1 + pct / 100.0), 2)
        r["qty"] = round(r["qty"], 2)
        if "squares" in spec.quantity and r["unit"] == "SF":
            r["squares"] = round((r.get("order_qty") or r["qty"]) / 100.0, 2)
    if "per_room" in spec.quantity:
        pts = [{**it, "code": (it.get("assignment") or {}).get("code") or (it.get("assignment") or {}).get("condition_label")
                or it.get("code") or it.get("condition_tag")} for it in run.items
               if it["kind"] == "count" and (it.get("assignment") or {}).get("status") == "booked"]
        if pts:
            rooms = run.room_polygons({p["sheet_id"] for p in pts})
            if rooms:
                run.per_room = counts_per_room(pts, rooms)
            else:
                unresolved.append({"kind": "no_room_outlines", "why": "no room outlines on these sheets: counts are per "
                                   "sheet, not per room (take off the floors first for counts per room)"})
    if "base" in spec.quantity and run.sheets_with_items():
        lines += _base(run)
    finishes = {(it.get("assignment") or {}).get("code_id") for it in run.items
                if (it.get("assignment") or {}).get("status") == "booked" and it["kind"] == "area"}
    if "transitions" in spec.quantity and run.sheets_with_items() and len(finishes - {None}) >= 2:
        lines += _transitions(run)          # a joint needs two finishes
    return {"rows": sorted(out, key=lambda r: (str(r.get("code") or "~"), r["unit"])), "lines": lines,
            "unresolved": unresolved}


def _base(run) -> list:
    if not any(c["facts"].get("family") == "base" for c in run.record.of_kind("code")):
        run.quantity_notes.append("no base code in the record: base not derived")
        return []
    try:
        b = run.platform.base_step(run.sheets_with_items())
    except Exception as error:   # noqa: BLE001
        run.errors.append({"step": "quantities", "tool": "derive_base", "why": str(error)[:300]})
        return []
    out = []
    for code, v in (b or {}).get("by_code", {}).items():
        out.append({"code": code, "unit": "LF", "qty": float(v.get("lf") or 0), "items": int(v.get("rooms") or 0),
                    "proposed": int(v.get("proposed") or 0), "already": int(v.get("already") or 0),
                    "condition_id": v.get("condition_id"), "basis": ["room perimeter less the door openings read off the plan"],
                    "what": "base"})
    for n in (b or {}).get("none") or []:
        run.unresolved.append({"kind": "room_without_base", "item": n.get("shape_id"), "why": n.get("why")})
    for f in (b or {}).get("failed") or []:
        run.errors.append({"step": "quantities", "tool": "derive_base", "why": f"{f.get('code')}: {f.get('why')}"})
    return out


def _transitions(run) -> list:
    try:
        t, needs = run.platform.transitions_step(run.sheets_with_items())
    except Exception as error:   # noqa: BLE001
        run.errors.append({"step": "quantities", "tool": "derive_transitions", "why": str(error)[:300]})
        return []
    t = t or {}
    for n in needs or []:
        # the person reads this line (procedures.receipt): plain words, not the tool's own note for the model
        pair = " and ".join(n.get("between") or []) or "two finishes"
        places = int(n.get("runs") or 0)
        why = (f"{places} place{'s' if places != 1 else ''} where {pair} meet across a wall ({n.get('length_lf')} LF): "
               "add a threshold where a door opens there" if places else n.get("why"))
        run.unresolved.append({"kind": "transition", "why": why, "lf": n.get("length_lf"), "pair": "/".join(n.get("between") or [])})
    for w in (t.get("withheld") or [])[:40]:
        run.unresolved.append({"kind": "transition_withheld", "sheet_id": w.get("sheet_id"), "at": w.get("at"),
                               "pair": "/".join(w.get("between") or []),
                               "why": f"{w.get('length_lf')} LF where {' and '.join(w.get('between') or [])} meet across a "
                                      "wall: add a threshold here if a door opens"})
    if not t.get("total_lf") and not t.get("proposed"):
        return []
    return [{"code": "transitions", "unit": "LF", "qty": float(t.get("total_lf") or 0), "items": int(t.get("proposed") or 0),
             "proposed": int(t.get("proposed") or 0), "already": int(t.get("already_on_canvas") or 0),
             "basis": ["butt joints where two finishes meet in one space"], "what": "transitions"}]


