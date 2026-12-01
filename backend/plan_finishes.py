"""What the plan says goes in each drawn area: the finish codes printed inside it, by what the schedule says each code is.

A room's tag box prints its finishes as codes (Office Building A161A: "PTL-1 / RB-1 / CPT-2" under OFFICE A212: wall paint,
base, floor), and the schedule section each code sits in says which is which (floor_auto.finish_legend role). This reads
the index's plan tags inside a shape's outline, never a PDF and never a model: the same answer for a floor takeoff's
UNASSIGNED rooms, the assistant, a person's click on a shape, and the wall finishes of the same rooms.
"""
from __future__ import annotations

from collections import Counter

ROLES = ("floor", "base", "paint", "wall_tile", "transition")
# A room's hatch this far from the swatch of the code printed inside it contradicts the code: a reference box with a leader
# into a neighbour (Office Building A161A: "REF-ELEV / PBT-1 / PTF-1" and "- / - / PTF-3" stand inside the crosshatched offices
# A105 and A106; their leaders run into the restrooms and the elevator). The shape is listed to check, never moved.
HATCH_CONTRADICTS = 1.0


def _tables(graph: dict, sheet_id: str) -> list:
    return [t["region"] for t in graph.get("tables") or [] if isinstance(t, dict) and t.get("sheet") == sheet_id
            and isinstance(t.get("region"), list) and len(t["region"]) == 4]


def plan_codes(graph: dict, legend: dict, sheet_id: str) -> list[dict]:
    """[{code, role, x, y}] finish codes drawn on the plan part of a sheet (page fractions), schedule cells left out."""
    import floor_auto
    regions = _tables(graph, sheet_id)
    out = []
    for t in graph.get("tags") or []:
        b = t.get("bbox") if isinstance(t, dict) and t.get("sheet") == sheet_id else None
        if not (isinstance(b, list) and len(b) == 4) or t.get("in_table"):
            continue
        row = legend.get(floor_auto._norm(t.get("text")))
        if not row or row.get("role") not in ROLES:
            continue
        x, y = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if any(r[0] <= x <= r[2] and r[1] <= y <= r[3] for r in regions):
            continue
        out.append({"code": row["code"], "role": row["role"], "x": x, "y": y})
    return out


def rooms_on(graph: dict, sheet_id: str) -> list[dict]:
    return [{"tag": r["tag"], "name": r.get("name") or "", "x": (r["bbox"][0] + r["bbox"][2]) / 2,
             "y": (r["bbox"][1] + r["bbox"][3]) / 2, "h": max(r["bbox"][3] - r["bbox"][1], 1e-4)}
            for r in graph.get("rooms") or [] if isinstance(r, dict) and r.get("sheet") == sheet_id
            and isinstance(r.get("bbox"), list) and len(r["bbox"]) == 4]


def inside(verts_norm: list, codes: list[dict], rooms: list[dict]) -> dict:
    """{floor: [code, ...] most printed first, base, paint, wall_tile, transition, rooms: [{tag, name}]} inside one outline."""
    from shapely.geometry import Point, Polygon
    try:
        poly = Polygon(verts_norm).buffer(0)
    except Exception:   # noqa: BLE001 - a broken outline holds nothing
        return {r: [] for r in (*ROLES, "rooms")}
    got = {r: Counter() for r in ROLES}
    for c in codes:
        if poly.contains(Point(c["x"], c["y"])):
            got[c["role"]][c["code"]] += 1
    out = {r: [code for code, _ in got[r].most_common()] for r in ROLES}
    out["rooms"] = [{"tag": r["tag"], "name": r["name"]} for r in rooms if poly.contains(Point(r["x"], r["y"]))]
    return out


def suggest(ann: dict, graph: dict, legend: dict, *, sheet_ids=None, shape_ids=None, hatch=None) -> list[dict]:
    """One row per area shape: what the plan prints inside it and the floor condition that follows.

    action: "ok" (already on the code the plan prints), "assign" (one floor code printed beside the room's number),
    "check" (one floor code inside, but the room's hatch is far from that code's legend swatch: a neighbour's box),
    "mixed" (two or more floor codes: rooms merged across a finish change, split before booking), "none" (no floor code
    printed inside: the hatch or a person answers), "not_in_scope" (the room carries the hatch the sheet keys as outside
    the job: withdraw it, citing the note). ``hatch(shape)`` (hatch_match.room_hatch, bound to the sheet) is
    optional: {code, dist, swatches: {code: distance}}. A room with no code inside takes a confident hatch's code
    ("assign", from "hatch")."""
    import floor_auto
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    by_tag = {floor_auto._norm(c.get("finish_tag")): c for c in conds.values()}
    wanted = set(shape_ids or [])
    cache: dict = {}
    rows = []
    for s in ann.get("shapes") or []:
        if wanted and s.get("id") not in wanted:
            continue
        sid = s.get("sheet_id")
        if (sheet_ids and sid not in sheet_ids) or (s.get("measure_role") or "floor_area") != "floor_area" \
                or len(s.get("verts_norm") or []) < 3:
            continue
        if sid not in cache:
            cache[sid] = (plan_codes(graph, legend, sid), rooms_on(graph, sid))
        got = inside(s["verts_norm"], *cache[sid])
        current = (conds.get(s.get("condition_id")) or {}).get("finish_tag") or ""
        floors, source = got["floor"], "tag"
        h = None
        if hatch is not None and len(floors) <= 1:
            try:
                h = hatch(s)
            except Exception:   # noqa: BLE001 - a hatch read is a second opinion; never fail the read on it
                h = None
        out_of_scope = bool(h and h.get("code") == "NOT IN SCOPE")
        if out_of_scope:
            floors, source = [], "hatch"
        elif not floors and h and h.get("code"):
            floors, source = [h["code"]], "hatch"
        if out_of_scope:
            action = "not_in_scope"
        elif len(floors) > 1:
            action = "mixed"
        elif not floors:
            action = "none"
        elif floor_auto._norm(current) == floor_auto._norm(floors[0]):
            action = "ok"
        elif source == "tag" and h and floors[0] in (h.get("swatches") or {}) \
                and h["swatches"][floors[0]] > HATCH_CONTRADICTS:
            action = "check"
        else:
            action = "assign"
        target = by_tag.get(floor_auto._norm(floors[0])) if len(floors) == 1 else None
        rows.append({"shape_id": s.get("id"), "sheet_id": sid, "current": current, "action": action,
                     "floor": floors, "base": got["base"], "paint": got["paint"], "wall_tile": got["wall_tile"],
                     "rooms": got["rooms"], "condition_id": (target or {}).get("id"), "source": source if floors else "",
                     "hatch": {k: h.get(k) for k in ("code", "nearest", "dist", "note")} if h else None,
                     "pencil": (s.get("origin") or {}).get("reviewed") is False})
    return rows
