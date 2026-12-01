"""The exterior and specialty trade suites' Assistant routes: roof accessories, siding, soffit & fascia, glazing, the
acoustical ceiling grid, and the plumbing and electrical rollups (ported from the open-source app, 2026-11-20).

Every route reads quantities ALREADY on the canvas (a condition's shapes, accepted and, unless include_pencil is false,
pending), runs the pure math in suites/trade_math.py with the inputs the documents or the person state, and returns the
figures with where each came from. Nothing is measured here and nothing is guessed: a pitch, a soffit depth, a module or
a hanger spacing the call does not carry comes back as needs_you, and an allowance is reported as an allowance.

propose:false (the default) reports only. propose:true writes the quantities as PENDING build-up rows (basis manual, the
figured quantity, origin reviewed:false like propose_condition_edit) on the trade's condition, so the contractor accepts
or rejects each row on the canvas and an accepted row lands in the estimate. Re-running updates the rows it wrote before
(a pending row in place, an accepted row by a pending patch) and never duplicates them; a row someone else wrote is never
touched. Agent routes, like every takeoff tool (main._require_agent).
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

import store
from suites import trade_math as tm

router = APIRouter()

ROW_METHOD = "trade_suite_v1"


# ── shared readers ─────────────────────────────────────────────────────────

def _guard(project_id: str, request: Request) -> dict:
    import main
    u = main._require_agent(request)
    if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
        raise HTTPException(404, "project not found")
    return u


def _annotations(project_id: str) -> dict:
    import main
    from project_lock import project_write_lock
    with project_write_lock(project_id), main._ANN_LOCK:
        return main._read_annotations(project_id)


def _norm(tag) -> str:
    from modules.estimator_guide.extract_merge import norm_tag
    return norm_tag(tag or "")


def _find(ann: dict, ref: str | None) -> dict | None:
    """A condition by id, else by finish tag (case, spaces and hyphens ignored)."""
    if not ref:
        return None
    conds = ann.get("conditions") or []
    hit = next((c for c in conds if c.get("id") == ref), None)
    if hit is None and (key := _norm(ref)):
        hit = next((c for c in conds if _norm(c.get("finish_tag")) == key), None)
    return hit


def _pick(ann: dict, ref: str, which: str) -> dict:
    hit = _find(ann, ref)
    if hit is None:
        tags = ", ".join(t for t in (c.get("finish_tag") for c in ann.get("conditions") or []) if t) or "(none)"
        raise HTTPException(422, f"{which}: no condition {ref!r} — tags: {tags}")
    return hit


def _label(cond: dict | None) -> str:
    return str((cond or {}).get("finish_tag") or (cond or {}).get("id") or "")


def _pending(shape: dict) -> bool:
    return (shape.get("origin") or {}).get("reviewed") is False


def _shapes(ann: dict, cond: dict | None, include_pencil: bool, roles: tuple[str, ...]) -> list[dict]:
    if cond is None:
        return []
    return [s for s in ann.get("shapes") or [] if s.get("condition_id") == cond.get("id")
            and (s.get("measure_role") or "floor_area") in roles and (include_pencil or not _pending(s))]


class _Scale:
    """Feet per normalized page unit on each sheet (x across, y down): page points x 2 px/pt x the sheet's units_per_px,
    the frame main._shape_area_sf measures in. A sheet without a scale or a source page has none."""

    def __init__(self, project_id: str, ann: dict):
        self.project_id, self.ann, self.cache = project_id, ann, {}

    def for_shape(self, shape: dict) -> tuple[float, float] | None:
        """The shape's scale: the viewport (calibration_regions) that holds ALL its points, else the sheet's own when it lies
        clear of every viewport; none only where it crosses a viewport edge (agent_runtime.calibration.shape_upp)."""
        from agent_runtime.calibration import shape_upp
        sheet = shape.get("sheet_id")
        row = next((s for s in self.ann.get("sheets") or [] if s.get("sheet_id") == sheet), None) or {}
        upp = shape_upp(row, shape)
        if upp <= 0:
            return None
        return self(sheet, upp)

    def __call__(self, sheet: str, region_upp: float | None = None) -> tuple[float, float] | None:
        key = (sheet, region_upp)
        if key not in self.cache:
            import sheet_image
            upp = region_upp or float(next((s.get("units_per_px") for s in self.ann.get("sheets") or [] if s.get("sheet_id") == sheet), 0) or 0)
            got = None
            if upp > 0:
                try:
                    w, h, _rot = sheet_image.sheet_page_pt(store.PROJECTS_DIR / self.project_id / "source", sheet)
                    got = (w * 2.0 * upp, h * 2.0 * upp)
                except (FileNotFoundError, IndexError, ValueError):
                    got = None
            self.cache[key] = got
        return self.cache[key]


def _ring_ft(shape: dict, scale: _Scale) -> list[tuple[float, float]] | None:
    f = scale.for_shape(shape)
    pts = shape.get("verts_norm") or []
    if not f or len(pts) < 2:
        return None
    return [(float(x) * f[0], float(y) * f[1]) for x, y in pts]


def _plan_sf(shape: dict, scale: _Scale) -> float:
    """A shape's PLAN area: a pitched condition stores plan_sf beside its sloped area_sf."""
    c = shape.get("computed") or {}
    for key in ("plan_sf", "area_sf"):
        if c.get(key) is not None:
            return float(c[key] or 0)
    ring = _ring_ft(shape, scale)
    return tm.ring_area_sf(ring) if ring and len(ring) >= 3 else 0.0


def _plan_lf(shape: dict, scale: _Scale) -> float:
    """A roof or soffit edge's PLAN length: a pitched condition stores plan_lf beside its sloped perimeter_lf (the math
    makes it true itself), and a run with vertical legs stores plan_lf beside its total."""
    c = shape.get("computed") or {}
    for key in ("plan_lf", "perimeter_lf"):
        if c.get(key) is not None:
            return float(c[key] or 0)
    ring = _ring_ft(shape, scale)
    return tm.polyline_length(ring) if ring else 0.0


def _run_lf(shape: dict, scale: _Scale) -> float:
    """A conduit or pipe run's TOTAL length: perimeter_lf, its drops and rises included (computed.vertical_lf: the legs
    the canvas adds to a run, shapeMetrics.linearVerticalFt), since the material travels them."""
    c = shape.get("computed") or {}
    if c.get("perimeter_lf") is not None:
        return float(c["perimeter_lf"] or 0)
    ring = _ring_ft(shape, scale)
    return tm.polyline_length(ring) if ring else 0.0


def _perimeter_lf(shape: dict, scale: _Scale) -> float:
    c = shape.get("computed") or {}
    if c.get("perimeter_lf") is not None:
        return float(c["perimeter_lf"] or 0)
    ring = _ring_ft(shape, scale)
    return tm.ring_perimeter(ring) if ring and len(ring) >= 3 else 0.0


def _measure(kind: str, shapes: list[dict], scale: _Scale) -> float:
    if kind == "area":
        return sum(_plan_sf(s, scale) * (-1 if s.get("measure_role") == "deduct" else 1) for s in shapes)
    if kind == "linear":
        return sum(_plan_lf(s, scale) for s in shapes)
    if kind == "run":
        return sum(_run_lf(s, scale) for s in shapes)
    return float(sum(int((s.get("computed") or {}).get("count") or 1) for s in shapes))


def _source(cond: dict | None, shapes: list[dict], value: float, note: str = "") -> dict:
    out = {"condition": _label(cond) or None, "shapes": len(shapes), "pending_shapes": sum(_pending(s) for s in shapes),
           "value": tm.r2(value)}
    if note:
        out["note"] = note
    return out


def _cond_pitch(cond: dict | None) -> float | None:
    for raw in ((cond or {}).get("pitch_rise"), ((cond or {}).get("params") or {}).get("pitch_rise")):
        got = tm.parse_pitch(raw) if raw not in (None, "") else None
        if got:
            return got
    return None


def _multiplier(cond: dict | None) -> int:
    try:
        return max(1, int((cond or {}).get("multiplier") or 1))
    except (TypeError, ValueError):
        return 1


def _x(cond: dict | None, value: float) -> float:
    """A condition's measured quantity times its ×N unit multiplier (measure one typical unit, count it N: totals.js
    conditionTotals applies it to every quantity, so every figure derived from the condition must too)."""
    return value * _multiplier(cond)


def _mnote(cond: dict | None, note: str = "") -> str:
    n = _multiplier(cond)
    return note if n == 1 else (f"{note}; " if note else "") + f"x{n} multiplier applied"


# ── pending build-up rows ──────────────────────────────────────────────────

def _propose_rows(project_id: str, cond_id: str, suite: str, tool: str, rows: list[dict], inputs: dict,
                  save_inputs: dict | None = None) -> dict:
    """Write ``rows`` [{row, item, role, unit, qty, how}] on the condition as pending manual-quantity build-up rows. A
    row this tool wrote before is matched by its ``source.row``: pending, it is updated in place; accepted, a pending
    patch proposes the new quantity (unchanged quantities are left alone). Rows of anyone else are never touched."""
    import main
    from deps import AGENT_ACTOR
    from project_lock import project_write_lock
    ts = datetime.now(timezone.utc).isoformat()
    ts36 = main._b36(int(datetime.now(timezone.utc).timestamp() * 1000))
    added, updated, patched, unchanged, held = [], [], [], [], []
    with project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
        cond = next((c for c in ann.get("conditions") or [] if c.get("id") == cond_id), None)
        if cond is None:
            raise HTTPException(404, f"no condition {cond_id!r}")
        if save_inputs:
            # the card under the condition figures from cond.trade_inputs: save what this tool used, or its own rows
            # read as "no longer figured from these inputs" (trade round 2026-11-21, roof pitch 1:12).
            ti = cond.setdefault("trade_inputs", {})
            for k, v in save_inputs.items():
                if v not in (None, "") and ti.get(k) in (None, ""):
                    ti[k] = v
        declined = {d.get("row"): d for d in cond.get("declined_rows") or []
                    if isinstance(d, dict) and d.get("suite") == suite and d.get("tool") == tool}
        if declined:
            for r in rows:
                if r.get("row") in declined:
                    held.append({"row": r.get("row"), "item": r.get("item"),
                                 "why": f"left out by the answer to {declined[r['row']].get('by') or 'a decision'}"})
            rows = [r for r in rows if r.get("row") not in declined]
        buildup = cond.setdefault("buildup", [])
        mine = {(r.get("source") or {}).get("row"): r for r in buildup
                if (r.get("source") or {}).get("suite") == suite and (r.get("source") or {}).get("tool") == tool}
        ours = {id(r) for r in mine.values()}
        foreign = [r for r in buildup if id(r) not in ours]
        def _priced(r):
            return bool(r.get("cost_item_ref")) or any((r.get(k) or 0) > 0 for k in ("unit_cost", "unit_price", "price", "material_cost")
                                                         if isinstance(r.get(k), (int, float)))
        # concrete (coordinator 2026-11-21): the ready-mix row is held only by a PRICED concrete item of the condition; an unpriced
        # placeholder holds nothing (a silently missing pour is a bid error). Other suites hold against any finish row of their own.
        foreign_finish = next((r for r in foreign if r.get("role") == "finish" and (suite != "concrete" or _priced(r))), None)
        _key = lambda t: "".join(ch for ch in str(t or "").lower() if ch.isalnum())          # noqa: E731
        by_name = {_key(r.get("item")): r for r in foreign if _key(r.get("item"))}
        for i, row in enumerate(rows):
            qty = float(row["qty"])
            source = {"suite": suite, "tool": tool, "row": row["row"], "how": row["how"], "inputs": inputs, "figured_ts": ts}
            old = mine.get(row["row"])
            origin = (old or {}).get("origin") or {}
            if old is None and by_name.get(_key(row["item"])) is not None:
                twin = by_name[_key(row["item"])]
                held.append({"key": None, "item": row["item"], "qty": qty, "unit": row["unit"],
                             "why": (f"{_label(cond)} already has a row named {twin.get('item')!r}: adding {row['item']!r} would count it "
                                     f"twice. Set that row to {qty} {row['unit'].upper()} ({row['how']}), or remove it and propose again.")})
            elif old is None and row["role"] == "finish" and foreign_finish is not None:
                # the condition prices its own finish: a second covering line would double the order in the estimate
                why = (f"Priced by {foreign_finish.get('item') or 'its own concrete item'}: {_label(cond)} already carries a priced concrete "
                       f"item, so {row['item']!r} is held ({qty} {row['unit'].upper()}, {row['how']})." if suite == "concrete" else
                       f"{_label(cond)} already has its own finish row {foreign_finish.get('item') or 'finish'!r}: adding "
                       f"{row['item']!r} would count the covering twice. Set that row to {qty} {row['unit'].upper()} "
                       f"({row['how']}), or remove it and propose again.")
                held.append({"key": None, "item": row["item"], "qty": qty, "unit": row["unit"], "why": why})
            elif old is None:
                key = f"bld-{ts36}-{main._b36(i)}"
                buildup.append({
                    "key": key, "item": row["item"], "role": row["role"], "unit": row["unit"], "basis": "manual",
                    "manual_qty": qty, "waste_pct": 0.0, "waste_src": "condition",
                    "waste_note": "Any waste is figured into the quantity (see spec).", "spec": row["how"][:300],
                    "src": "agent", "source": source,
                    "origin": {"method": "mcp_agent_v1", "actor": AGENT_ACTOR, "reviewed": False, "proposed_ts": ts,
                               "op": "add", "by": ROW_METHOD}})
                added.append({"key": key, "item": row["item"], "qty": qty, "unit": row["unit"]})
            elif origin.get("reviewed") is False and origin.get("op") == "add":
                old.update({"manual_qty": qty, "spec": row["how"][:300], "source": source, "item": row["item"]})
                updated.append({"key": old["key"], "item": row["item"], "qty": qty, "unit": row["unit"]})
            elif origin.get("reviewed") is False:
                held.append({"key": old.get("key"), "item": row["item"], "why": "a proposal on this row is pending: accept or reject it first"})
            elif math.isclose(float(old.get("manual_qty") or 0), qty, rel_tol=0, abs_tol=1e-6):
                unchanged.append({"key": old.get("key"), "item": row["item"], "qty": qty})
            else:
                old["origin"] = {"method": "mcp_agent_v1", "actor": AGENT_ACTOR, "reviewed": False, "proposed_ts": ts,
                                 "op": "patch", "patch": {"manual_qty": qty, "spec": row["how"][:300]}, "by": ROW_METHOD}
                patched.append({"key": old.get("key"), "item": row["item"], "from": old.get("manual_qty"), "to": qty})
        wanted = {r["row"] for r in rows}
        gone = {k: r for k, r in mine.items() if k not in wanted}
        # a row this tool proposed that nobody has accepted and that is no longer figured (the ice & water band was dropped,
        # the valley was removed) is withdrawn: left behind it would be accepted as a stale quantity. An accepted row is the
        # estimate's now: it stays and is reported.
        withdrawn = [{"key": r.get("key"), "item": r.get("item")} for r in gone.values()
                     if (r.get("origin") or {}).get("reviewed") is False and (r.get("origin") or {}).get("op") == "add"]
        if withdrawn:
            drop = {w["key"] for w in withdrawn}
            buildup[:] = [r for r in buildup if r.get("key") not in drop]
        stale = [{"key": r.get("key"), "item": r.get("item")} for r in gone.values() if r.get("key") not in {w["key"] for w in withdrawn}]
        rev = main._write_annotations(project_id, ann) if (added or updated or patched or withdrawn) else ann.get("rev")
    return {"condition": _label(cond), "added": added, "updated": updated, "patched": patched, "unchanged": unchanged,
            "held": held, "withdrawn": withdrawn, "no_longer_figured": stale, "rev": rev,
            "proposed_count": len(added) + len(updated) + len(patched)}


def _finish(out: dict, writes: list[dict] | None, propose: bool, noun: str) -> dict:
    """The honest receipt: what was figured, what was written (pending), what needs the person."""
    import main
    if writes is not None:
        out["proposed"] = writes
        out["proposed_count"] = sum(w["proposed_count"] for w in writes)
        out["status"] = "done"
    else:
        out["proposed_count"] = 0
        out.setdefault("status", "report_only" if not propose else "none_proposed")
    return main._receipt(out, noun=noun, read_only=not propose)


# ── roof accessories ───────────────────────────────────────────────────────

class _Edges(BaseModel):
    eave: float | None = Field(default=None, ge=0)
    rake: float | None = Field(default=None, ge=0)
    ridge: float | None = Field(default=None, ge=0)
    hip: float | None = Field(default=None, ge=0)
    valley: float | None = Field(default=None, ge=0)


class _IceWater(BaseModel):
    eave_ft: float | None = Field(default=None, ge=0, le=20)
    valley_ft: float | None = Field(default=None, ge=0, le=20)


class RoofAccessoriesBody(BaseModel):
    condition: str = "RF-FIELD"
    pitch: float | str | None = None
    plan_sf: float | None = Field(default=None, ge=0)
    edges: _Edges = Field(default_factory=_Edges)
    edge_conditions: dict[str, str] = Field(default_factory=dict)
    waste_pct: float | None = Field(default=None, ge=0, le=50)
    ice_water: _IceWater | None = None
    include_pencil: bool = True
    propose: bool = False


@router.post("/api/projects/{project_id}/canvas/roof-accessories")
async def roof_accessories(project_id: str, body: RoofAccessoriesBody, request: Request) -> dict:
    from suites import roofing
    _guard(project_id, request)
    ann = await run_in_threadpool(_annotations, project_id)
    field = _pick(ann, body.condition, "condition")
    scale = _Scale(project_id, ann)
    pitch = tm.parse_pitch(body.pitch) if body.pitch is not None else _cond_pitch(field)
    if pitch is None:
        return {"status": "needs_pitch", "condition": _label(field), "proposed_count": 0,
                "needs_you": [{"what": "roof pitch", "why": (f"{body.pitch!r} is not a pitch this tool reads" if body.pitch is not None
                                                             else "no pitch given and the field condition carries none")}],
                "next": ("Read the slope callout on the roof plan or sections (6/12, 1/4\" per ft) and call again with pitch; "
                         "none printed: raise an RFI. Never guess a pitch.")}
    shapes = _shapes(ann, field, body.include_pencil, ("floor_area", "deduct"))
    plan_sf = body.plan_sf if body.plan_sf is not None else _x(field, _measure("area", shapes, scale))
    sources: dict[str, Any] = {"plan_sf": {"stated": True, "value": body.plan_sf} if body.plan_sf is not None
                               else _source(field, shapes, plan_sf, _mnote(field))}
    edges, needs = {}, []
    for k, tag in roofing.EDGE_TAGS.items():
        stated = getattr(body.edges, k)
        if stated is not None:
            edges[k] = stated
            sources[k] = {"stated": True, "value": stated}
            continue
        cond = _find(ann, body.edge_conditions.get(k) or tag)
        runs = _shapes(ann, cond, body.include_pencil, ("linear",))
        edges[k] = _x(cond, _measure("linear", runs, scale))
        sources[k] = _source(cond, runs, edges[k], _mnote(cond) if cond else f"no {body.edge_conditions.get(k) or tag} condition: 0 LF")
    if plan_sf <= 0:
        needs.append({"what": "roof area", "why": f"{_label(field)} has no measured roof area"
                      + ("" if body.include_pencil else " (pending shapes were left out: include_pencil)")})
    q = tm.roof_quantities(pitch, plan_sf, edges, body.waste_pct,
                           body.ice_water.model_dump(exclude_none=True) if body.ice_water else None)
    out = {"tool": "roof_accessories", "condition": _label(field), "quantities": q, "sources": sources, "needs_you": needs,
           "next": ("Report squares with waste and its source, sloped SF, drip edge, starter, ridge cap, underlayment"
                    + (", ice & water" if q.get("ice_water_sf") else "") + " and every not_figured item."
                    + ("" if body.propose else " propose:true puts them on the field condition as pending rows."))}
    writes = None
    if body.propose and plan_sf > 0:
        inputs = {"pitch": pitch, "plan_sf": tm.r2(plan_sf), "edges_plan_lf": q["edges_plan_lf"], "waste_pct": q["waste_pct"]}
        writes = [await run_in_threadpool(_propose_rows, project_id, field["id"], "roofing", "roof_accessories",
                                          roofing.rows(q), inputs,
                                          {"pitch": f"{tm.r2(pitch):g}/12", "waste_pct": body.waste_pct})]
    return _finish(out, writes, body.propose, "row")


# ── siding ─────────────────────────────────────────────────────────────────

class SidingBody(BaseModel):
    condition: str = "SD-WALL"
    openings_condition: str = "SD-OPEN"
    door_openings: list[str] = Field(default_factory=list, max_length=500)
    outside_corner_condition: str = "SD-OSC"
    inside_corner_condition: str = "SD-ISC"
    outside_corner_lf: float | None = Field(default=None, ge=0)
    inside_corner_lf: float | None = Field(default=None, ge=0)
    waste_pct: float | None = Field(default=None, ge=0, le=50)
    exposure_in: float | None = Field(default=None, gt=0, le=24)
    piece_length_ft: float | None = Field(default=None, gt=0, le=40)
    include_pencil: bool = True
    propose: bool = False


@router.post("/api/projects/{project_id}/canvas/siding-takeoff")
async def siding_takeoff(project_id: str, body: SidingBody, request: Request) -> dict:
    from suites import siding
    _guard(project_id, request)
    ann = await run_in_threadpool(_annotations, project_id)
    wall_cond = _pick(ann, body.condition, "condition")
    scale = _Scale(project_id, ann)
    doors = set(body.door_openings)
    walls, openings, unscaled = [], [], []
    for s in _shapes(ann, wall_cond, body.include_pencil, ("floor_area", "surface_area", "deduct")):
        ring = _ring_ft(s, scale)
        if ring is None or len(ring) < 3:
            unscaled.append(s.get("id"))
            continue
        if s.get("measure_role") == "deduct":       # an opening cut out of the wall on its own condition
            openings.append({"id": s["id"], "ring": ring, "sides": 3 if s["id"] in doors else 4, "sheet": s.get("sheet_id"),
                             "n": _multiplier(wall_cond)})
        else:
            walls.append({"id": s["id"], "ring": ring, "sheet": s.get("sheet_id"), "n": _multiplier(wall_cond)})
    open_cond = _find(ann, body.openings_condition)
    for s in _shapes(ann, open_cond, body.include_pencil, ("floor_area", "deduct")):
        ring = _ring_ft(s, scale)
        if ring is None or len(ring) < 3:
            unscaled.append(s.get("id"))
            continue
        openings.append({"id": s["id"], "ring": ring, "sides": 3 if s["id"] in doors else 4, "sheet": s.get("sheet_id"),
                         "n": _multiplier(open_cond)})
    corners = {}
    for which, stated, ref in (("outside", body.outside_corner_lf, body.outside_corner_condition),
                               ("inside", body.inside_corner_lf, body.inside_corner_condition)):
        if stated is not None:
            corners[which] = (stated, {"stated": True, "value": stated})
        else:
            c = _find(ann, ref)
            runs = _shapes(ann, c, body.include_pencil, ("linear",))
            v = _x(c, _measure("linear", runs, scale))
            corners[which] = (v, _source(c, runs, v, _mnote(c) if c else f"no {ref} condition: 0 LF"))
    q = tm.siding_quantities(walls, openings, corners["outside"][0], corners["inside"][0], body.waste_pct,
                             body.exposure_in, body.piece_length_ft)
    unknown = sorted(doors - {o["id"] for o in openings})
    needs = []
    # an opening that stands on its wall's bottom line is a door (or a storefront): it is trimmed on 4 sides and the
    # starter runs across it unless the person names it. Ask, never guess either way.
    on_ground = []
    for o in openings:
        if o["sides"] != 4:
            continue
        oy = max(p[1] for p in o["ring"])
        ox = (min(p[0] for p in o["ring"]), max(p[0] for p in o["ring"]))
        for w in walls:
            if w["sheet"] != o["sheet"]:
                continue
            wx = (min(p[0] for p in w["ring"]), max(p[0] for p in w["ring"]))
            if abs(oy - max(p[1] for p in w["ring"])) <= 0.5 and ox[0] < wx[1] and ox[1] > wx[0]:
                on_ground.append(o["id"])
                break
    if on_ground:
        needs.append({"what": "door_openings", "shape_ids": on_ground[:50],
                      "why": (f"{len(on_ground)} opening(s) stand on a wall's bottom line (doors?): trimmed on 4 sides and the starter "
                              "runs across them. Name the doors in door_openings (3 trim sides, starter cut out), or leave them as windows")})
    if unscaled:
        needs.append({"what": "sheet scale", "why": f"{len(unscaled)} shape(s) have no usable scale (a sheet with no scale, or a shape crossing a viewport scale's edge): left out", "shape_ids": unscaled[:50]})
    if unknown:
        needs.append({"what": "door_openings", "why": "not openings of this wall or its openings condition", "shape_ids": unknown})
    if not walls:
        needs.append({"what": "wall faces", "why": f"{_label(wall_cond)} has no wall faces traced on a scaled elevation"})
    idle = q.get("idle_openings") or []
    if idle:
        needs.append({"what": "openings", "shape_ids": idle[:50],
                      "why": (f"{len(idle)} opening(s) cut nothing: outside every sided wall on their sheet, or already inside another "
                              "opening. They take no SF off the siding and get no trim")})
    if not (body.exposure_in and body.piece_length_ft):
        needs.append({"what": "lap pieces", "why": "exposure_in and piece_length_ft (spec / product) not given: pieces not figured"})
    out = {"tool": "siding_takeoff", "condition": _label(wall_cond), "quantities": q, "needs_you": needs,
           "sources": {"walls": len(walls), "openings": len(openings), "doors": len(doors & {o["id"] for o in openings}),
                       "outside_corner": corners["outside"][1], "inside_corner": corners["inside"][1]},
           "next": "Report net SF and squares, order SF with its waste source, starter, opening trim, corners and pieces."}
    writes = None
    if body.propose and walls:
        inputs = {"walls": len(walls), "openings": len(openings), "waste_pct": q["waste_pct"],
                  "exposure_in": body.exposure_in, "piece_length_ft": body.piece_length_ft}
        writes = [await run_in_threadpool(_propose_rows, project_id, wall_cond["id"], "siding", "siding_takeoff",
                                          siding.rows(q), inputs)]
    return _finish(out, writes, body.propose, "row")


# ── soffit & fascia ────────────────────────────────────────────────────────

class _Vent(BaseModel):
    attic_sf: float | None = Field(default=None, gt=0)
    attic_condition: str | None = None
    ratio: float = Field(gt=0)
    intake_share: float | None = Field(default=None, ge=0, le=1)
    nfa_in2_per_lf: float | None = Field(default=None, gt=0)


class SoffitBody(BaseModel):
    condition: str = "SF-SOFFIT"
    overhang_in: float | None = Field(default=None, gt=0, le=120)
    rake_overhang_in: float | None = Field(default=None, gt=0, le=120)
    pitch: float | str | None = None
    eave_lf: float | None = Field(default=None, ge=0)
    rake_plan_lf: float | None = Field(default=None, ge=0)
    eave_condition: str = "RF-EAVE"
    rake_condition: str = "RF-RAKE"
    outside_corners: int | None = Field(default=None, ge=0, le=500)
    waste_pct: float | None = Field(default=None, ge=0, le=50)
    vent: _Vent | None = None
    include_pencil: bool = True
    propose: bool = False


@router.post("/api/projects/{project_id}/canvas/soffit-fascia-takeoff")
async def soffit_fascia_takeoff(project_id: str, body: SoffitBody, request: Request) -> dict:
    from suites import soffit_fascia
    _guard(project_id, request)
    ann = await run_in_threadpool(_annotations, project_id)
    target = _pick(ann, body.condition, "condition")
    if body.overhang_in is None:
        return {"status": "needs_overhang", "condition": _label(target), "proposed_count": 0,
                "needs_you": [{"what": "soffit depth", "why": "overhang_in not given"}],
                "next": ("Read the soffit depth (horizontal, wall face to fascia) off the wall section or eave detail and call "
                         "again with overhang_in; not dimensioned: raise an RFI.")}
    scale = _Scale(project_id, ann)
    lens, sources = {}, {}
    for key, stated, ref in (("eave", body.eave_lf, body.eave_condition), ("rake", body.rake_plan_lf, body.rake_condition)):
        if stated is not None:
            lens[key], sources[key] = stated, {"stated": True, "value": stated}
        else:
            c = _find(ann, ref)
            runs = _shapes(ann, c, body.include_pencil, ("linear",))
            lens[key] = _x(c, _measure("linear", runs, scale))
            sources[key] = _source(c, runs, lens[key], _mnote(c) if c else f"no {ref} condition: 0 LF")
    pitch = tm.parse_pitch(body.pitch) if body.pitch is not None else (_cond_pitch(_find(ann, body.rake_condition))
                                                                       or _cond_pitch(_find(ann, "RF-FIELD")))
    if body.pitch is not None and pitch is None:
        raise HTTPException(422, f"pitch: {body.pitch!r} is not a pitch this tool reads")
    vent = None
    needs = []
    if body.vent:
        attic = body.vent.attic_sf
        if attic is None and body.vent.attic_condition:
            c = _find(ann, body.vent.attic_condition)
            shapes = _shapes(ann, c, body.include_pencil, ("floor_area", "deduct"))
            attic = _x(c, _measure("area", shapes, scale))
            sources["attic_sf"] = _source(c, shapes, attic, _mnote(c))
        if attic:
            vent = {"attic_sf": attic, "ratio": body.vent.ratio, "intake_share": body.vent.intake_share,
                    "nfa_in2_per_lf": body.vent.nfa_in2_per_lf}
        else:
            needs.append({"what": "attic area", "why": "vent needs attic_sf or an attic_condition with measured area"})
    if lens["eave"] <= 0 and lens["rake"] <= 0:
        needs.append({"what": "eaves and rakes", "why": "no eave or rake LF: measure RF-EAVE / RF-RAKE or pass eave_lf"})
    q = tm.soffit_quantities(lens["eave"], lens["rake"], body.overhang_in, body.rake_overhang_in, pitch,
                             body.outside_corners, body.waste_pct, vent)
    out = {"tool": "soffit_fascia_takeoff", "condition": _label(target), "quantities": q, "sources": sources,
           "pitch_used": pitch, "needs_you": needs,
           "next": "Report soffit SF and order SF, fascia LF, wall receiver LF, the vent figures and every not_figured item."}
    writes = None
    if body.propose and q["soffit_sf"] > 0:
        inputs = {"eave_lf": tm.r2(lens["eave"]), "rake_plan_lf": tm.r2(lens["rake"]), "overhang_in": body.overhang_in,
                  "rake_overhang_in": body.rake_overhang_in, "pitch": pitch, "waste_pct": q["waste_pct"]}
        writes = [await run_in_threadpool(_propose_rows, project_id, target["id"], "soffit_fascia",
                                          "soffit_fascia_takeoff", soffit_fascia.rows(q), inputs)]
    return _finish(out, writes, body.propose, "row")


# ── glazing ────────────────────────────────────────────────────────────────

class _Grid(BaseModel):
    shape_id: str
    bays: int = Field(ge=1, le=200)
    rows: int = Field(ge=1, le=200)


class GlazingBody(BaseModel):
    condition: str
    grid: list[_Grid] = Field(default_factory=list, max_length=1000)
    default_bays: int = Field(default=1, ge=1, le=200)
    default_rows: int = Field(default=1, ge=1, le=200)
    sightline_in: float | None = Field(default=None, ge=0, le=24)
    sealant_sides: int = Field(default=2, ge=1, le=2)
    include_pencil: bool = True
    propose: bool = False


@router.post("/api/projects/{project_id}/canvas/glazing-takeoff")
async def glazing_takeoff(project_id: str, body: GlazingBody, request: Request) -> dict:
    from suites import glazing
    _guard(project_id, request)
    ann = await run_in_threadpool(_annotations, project_id)
    cond = _pick(ann, body.condition, "condition")
    scale = _Scale(project_id, ann)
    grid = {g.shape_id: g for g in body.grid}
    sightline = body.sightline_in if body.sightline_in is not None else 2.0
    frames, needs, defaulted = [], [], []
    shapes = _shapes(ann, cond, body.include_pencil, ("floor_area", "surface_area"))
    for s in shapes:
        ring = _ring_ft(s, scale)
        if ring is None or len(ring) < 3:
            needs.append({"what": "sheet scale", "shape_id": s.get("id"), "why": "frame on a sheet with no scale: left out"})
            continue
        g = grid.get(s["id"])
        if g is None:
            defaulted.append(s["id"])
        frames.append(tm.glazing_opening(s["id"], ring, g.bays if g else body.default_bays, g.rows if g else body.default_rows,
                                         sightline, body.sealant_sides))
    unknown = sorted(set(grid) - {s.get("id") for s in shapes})
    if unknown:
        needs.append({"what": "grid", "why": f"not frames of {_label(cond)}", "shape_ids": unknown})
    if defaulted:
        needs.append({"what": "frame grid", "why": (f"{len(defaulted)} frame(s) not in grid: taken as {body.default_bays} bay(s) x "
                                                    f"{body.default_rows} row(s); read their grid off the elevation"),
                      "shape_ids": defaulted[:50]})
    if body.sightline_in is None:
        needs.append({"what": "sightline", "why": "sightline_in not given: 2\" carried (the suite's stated allowance); take it from the spec"})
    for f in frames:
        if not f["rectangular"]:
            needs.append({"what": "frame shape", "shape_id": f["id"], "why": "not a rectangle: lites and mullions are figured on its bounding box"})
    n = _multiplier(cond)          # x N identical units: every frame is built N times
    totals = {"frames": len(frames) * n, "frame_sf": tm.r2(sum(f["frame_sf"] for f in frames) * n),
              "lites": sum(f["lites"] for f in frames) * n, "glass_sf": tm.r2(sum(f["glass_sf"] for f in frames) * n),
              "vertical_mullion_lf": tm.r2(sum(f["vertical_mullion_lf"] for f in frames) * n),
              "horizontal_mullion_lf": tm.r2(sum(f["horizontal_mullion_lf"] for f in frames) * n),
              "perimeter_lf": tm.r2(sum(f["perimeter_lf"] for f in frames) * n),
              "sealant_lf": tm.r2(sum(f["sealant_lf"] for f in frames) * n), "sealant_sides": body.sealant_sides,
              "sightline_in": sightline, **({"multiplier": n} if n > 1 else {})}
    totals["mullion_lf"] = tm.r2(totals["vertical_mullion_lf"] + totals["horizontal_mullion_lf"])
    for f in frames:
        f.pop("mullions", None)
    out = {"tool": "glazing_takeoff", "condition": _label(cond), "frames": frames, "totals": totals, "needs_you": needs,
           "next": "Report per frame its grid, lite DLO and glass SF, the totals, and every needs_you row."}
    writes = None
    if body.propose and frames:
        inputs = {"frames": len(frames), "sightline_in": sightline, "sealant_sides": body.sealant_sides,
                  "grid": {k: [g.bays, g.rows] for k, g in grid.items()}}
        writes = [await run_in_threadpool(_propose_rows, project_id, cond["id"], "glazing", "glazing_takeoff",
                                          glazing.rows(totals), inputs)]
    return _finish(out, writes, body.propose, "row")


# ── acoustical ceiling grid ────────────────────────────────────────────────

class CeilingGridBody(BaseModel):
    condition: str
    module: str | None = None
    metric: bool = False
    hanger_spacing_ft: float | None = Field(default=None, gt=0, le=20)
    main_piece_ft: float | None = Field(default=None, gt=0, le=40)
    waste_pct: float | None = Field(default=None, ge=0, le=50)
    area_sf: float | None = Field(default=None, ge=0)
    perimeter_lf: float | None = Field(default=None, ge=0)
    include_pencil: bool = True
    propose: bool = False


def _module_hint(text: str) -> str:
    """The unit a bare module probably wants, as a question (never applied)."""
    import re
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)\s*", str(text))
    if not m:
        return ""
    big = max(float(m[1]), float(m[2]))
    guess = f"{m[1]}x{m[2]}mm" if big >= 100 else f"{m[1]}in x {m[2]}in" if big > 10 else ""
    return f": did you mean {guess}? call again with its unit" if guess else ""


@router.post("/api/projects/{project_id}/canvas/ceiling-grid")
async def ceiling_grid(project_id: str, body: CeilingGridBody, request: Request) -> dict:
    from suites import acoustical_ceilings
    _guard(project_id, request)
    ann = await run_in_threadpool(_annotations, project_id)
    cond = _pick(ann, body.condition, "condition")
    mod = tm.parse_ceiling_module(body.module, body.metric) if body.module else None
    if mod is None:
        return {"status": "needs_module", "condition": _label(cond), "proposed_count": 0,
                "needs_you": [{"what": "lay-in module", "why": (f"{body.module!r} is not a module this tool reads" + _module_hint(body.module)
                                                                 if body.module else "module not given")}],
                "next": ("Read the module off the RCP legend or finish schedule and call again with its unit: 2x2, 2x4, 24in x 48in, "
                         "600x600mm (or 600x600 with metric:true); a bare 24x48 is not guessed. Not stated: raise an RFI.")}
    scale = _Scale(project_id, ann)
    shapes = _shapes(ann, cond, body.include_pencil, ("floor_area", "deduct"))
    area = body.area_sf if body.area_sf is not None else _x(cond, max(0.0, _measure("area", shapes, scale)))
    perim = body.perimeter_lf if body.perimeter_lf is not None else _x(cond, sum(
        _perimeter_lf(s, scale) for s in shapes if s.get("measure_role") != "deduct"))
    try:
        q = tm.ceiling_quantities(area, perim, mod["w_ft"], mod["l_ft"], body.hanger_spacing_ft, body.main_piece_ft,
                                  body.waste_pct)
    except ValueError as e:
        raise HTTPException(422, f"module: {e}") from e
    needs = [] if area > 0 else [{"what": "ceiling area", "why": f"{_label(cond)} has no measured area: run ceiling_takeoff first"}]
    out = {"tool": "ceiling_grid", "condition": _label(cond), "module": mod, "quantities": q, "needs_you": needs,
           "sources": {"area_sf": {"stated": True, "value": body.area_sf} if body.area_sf is not None else _source(cond, shapes, area, _mnote(cond)),
                       "perimeter_lf": {"stated": True, "value": body.perimeter_lf} if body.perimeter_lf is not None
                       else {"from": "the ceiling areas' perimeters", "value": tm.r2(perim)}},
           "next": ("Report tiles and tiles to order with the waste source, main runners, cross tees, hangers, wall angle and "
                    "every not_figured item (a laid-out grid adds border cuts and perimeter hangers).")}
    writes = None
    if body.propose and area > 0:
        inputs = {"module": body.module, "metric": body.metric, "area_sf": tm.r2(area), "perimeter_lf": tm.r2(perim),
                  "hanger_spacing_ft": body.hanger_spacing_ft, "main_piece_ft": q["main_piece_ft"], "waste_pct": q["waste_pct"]}
        writes = [await run_in_threadpool(_propose_rows, project_id, cond["id"], "acoustical_ceilings", "ceiling_grid",
                                          acoustical_ceilings.rows(q), inputs)]
    return _finish(out, writes, body.propose, "row")


# ── electrical rollup ──────────────────────────────────────────────────────

class _Run(BaseModel):
    condition: str
    conductors: int = Field(default=3, ge=1, le=50)
    sets: int = Field(default=1, ge=1, le=50)
    slack_pct: float = Field(default=10, ge=0, le=50)


class _Fixture(BaseModel):
    condition: str
    whip_ft: float | None = Field(default=None, gt=0, le=100)


class ElectricalRollupBody(BaseModel):
    runs: list[_Run] = Field(default_factory=list, max_length=200)
    devices: list[str] = Field(default_factory=list, max_length=200)
    fixtures: list[_Fixture] = Field(default_factory=list, max_length=200)
    coupling_every_ft: float | None = Field(default=None, gt=0, le=40)
    strap_every_ft: float | None = Field(default=None, gt=0, le=40)
    include_pencil: bool = True
    propose: bool = False


@router.post("/api/projects/{project_id}/canvas/electrical-rollup")
async def electrical_rollup(project_id: str, body: ElectricalRollupBody, request: Request) -> dict:
    from suites import electrical
    _guard(project_id, request)
    if not (body.runs or body.devices or body.fixtures):
        raise HTTPException(422, "name at least one of runs, devices, fixtures")
    ann = await run_in_threadpool(_annotations, project_id)
    scale = _Scale(project_id, ann)
    allowances = []
    coupling = body.coupling_every_ft or 10.0
    strap = body.strap_every_ft or 10.0
    if body.coupling_every_ft is None:
        allowances.append("coupling_every_ft 10 (a 10 ft conduit stick): override with the product's length")
    if body.strap_every_ft is None:
        allowances.append("strap_every_ft 10: override with the spec / code support spacing")
    runs, devs, fixes, conds = [], [], [], {}
    for r in body.runs:
        c = _pick(ann, r.condition, "runs.condition")
        shapes = _shapes(ann, c, body.include_pencil, ("linear",))
        conds[_label(c)] = (c, "run")
        runs.append({"tag": _label(c), "conduit_lf": _measure("run", shapes, scale) * _multiplier(c),
                     "conductors": r.conductors, "sets": r.sets, "slack_pct": r.slack_pct})
    for ref in body.devices:
        c = _pick(ann, ref, "devices")
        conds[_label(c)] = (c, "device")
        devs.append({"tag": _label(c), "ea": int(_measure("count", _shapes(ann, c, body.include_pencil, ("count",)), scale)) * _multiplier(c)})
    for f in body.fixtures:
        c = _pick(ann, f.condition, "fixtures.condition")
        conds[_label(c)] = (c, "fixture")
        if f.whip_ft is None:
            allowances.append(f"{_label(c)}: whip_ft 6 carried: override with the spec's whip length")
        fixes.append({"tag": _label(c), "ea": int(_measure("count", _shapes(ann, c, body.include_pencil, ("count",)), scale)) * _multiplier(c),
                      "whip_ft": f.whip_ft or 6.0})
    q = tm.electrical_rollup(runs, devs, fixes, coupling, strap)
    out = {"tool": "electrical_rollup", "quantities": q, "allowances": allowances,
           "next": "Report wire LF per run, couplings, straps, boxes and plates, whip LF, and every allowance carried."}
    writes = None
    if body.propose:
        writes = []
        for row in q["runs"]:
            c = conds[row["tag"]][0]
            if (rs := electrical.run_rows(row)):
                writes.append(await run_in_threadpool(_propose_rows, project_id, c["id"], "electrical", "electrical_rollup", rs,
                                                      {k: row[k] for k in ("conduit_lf", "conductors", "sets", "slack_pct")}))
        for row in q["devices"]:
            if (rs := electrical.device_rows(row)):
                writes.append(await run_in_threadpool(_propose_rows, project_id, conds[row["tag"]][0]["id"], "electrical",
                                                      "electrical_rollup", rs, {"ea": row["ea"]}))
        for row in q["fixtures"]:
            if (rs := electrical.fixture_rows(row)):
                writes.append(await run_in_threadpool(_propose_rows, project_id, conds[row["tag"]][0]["id"], "electrical",
                                                      "electrical_rollup", rs, {"ea": row["ea"], "whip_ft": row["whip_ft"]}))
    return _finish(out, writes, body.propose, "row")


# ── plumbing rollup ────────────────────────────────────────────────────────

class _Pipe(BaseModel):
    condition: str
    hanger_every_ft: float | None = Field(default=None, gt=0, le=40)
    fittings_per_100_lf: float | None = Field(default=None, gt=0, le=200)
    insulate: bool = False


class _PlumbFixture(BaseModel):
    condition: str
    schedule_qty: int | None = Field(default=None, ge=0, le=100000)


class PlumbingRollupBody(BaseModel):
    pipes: list[_Pipe] = Field(default_factory=list, max_length=200)
    fixtures: list[_PlumbFixture] = Field(default_factory=list, max_length=500)
    include_pencil: bool = True
    propose: bool = False


@router.post("/api/projects/{project_id}/canvas/plumbing-rollup")
async def plumbing_rollup(project_id: str, body: PlumbingRollupBody, request: Request) -> dict:
    from suites import plumbing
    _guard(project_id, request)
    if not (body.pipes or body.fixtures):
        raise HTTPException(422, "name at least one of pipes, fixtures")
    ann = await run_in_threadpool(_annotations, project_id)
    scale = _Scale(project_id, ann)
    pipes, fixtures, conds = [], [], {}
    for p in body.pipes:
        c = _pick(ann, p.condition, "pipes.condition")
        conds[_label(c)] = c
        pipes.append({"tag": _label(c), "lf": _measure("run", _shapes(ann, c, body.include_pencil, ("linear",)), scale) * _multiplier(c),
                      "hanger_every_ft": p.hanger_every_ft, "fittings_per_100_lf": p.fittings_per_100_lf, "insulate": p.insulate})
    for f in body.fixtures:
        c = _pick(ann, f.condition, "fixtures.condition")
        fixtures.append({"tag": _label(c), "schedule_qty": f.schedule_qty,
                         "counted": int(_measure("count", _shapes(ann, c, body.include_pencil, ("count",)), scale)) * _multiplier(c)})
    q = tm.plumbing_rollup(pipes, fixtures)
    out = {"tool": "plumbing_rollup", "quantities": q, "needs_you": [{"why": s} for s in q["needs_you"]],
           "next": "Report per run LF, hangers, fittings allowance and insulation; per fixture the carried count and every needs_you row."}
    writes = None
    if body.propose:
        writes = []
        for row in q["pipes"]:
            if (rs := plumbing.rows(row)):
                writes.append(await run_in_threadpool(_propose_rows, project_id, conds[row["tag"]]["id"], "plumbing",
                                                      "plumbing_rollup", rs, {k: row.get(k) for k in ("lf", "hanger_every_ft", "fittings_per_100_lf")}))
    return _finish(out, writes, body.propose, "row")


# ── concrete ───────────────────────────────────────────────────────────────

class ConcreteCardBody(BaseModel):
    condition: str
    kind: str | None = Field(default=None, pattern="^(slab|placement|footing|pad)$")
    thickness_in: float | None = Field(default=None, gt=0, le=120)
    waste_pct: float | None = Field(default=None, ge=0, le=50)
    bar_size: str | None = Field(default=None, max_length=12)
    spacing_x_in: float | None = Field(default=None, gt=0, le=48)
    spacing_y_in: float | None = Field(default=None, gt=0, le=48)
    lap_pct: float | None = Field(default=None, ge=0, le=100)
    bars: int | None = Field(default=None, ge=1, le=50)
    width_in: float | None = Field(default=None, gt=0, le=240)
    depth_in: float | None = Field(default=None, gt=0, le=240)
    length_ft: float | None = Field(default=None, gt=0, le=100)
    width_ft: float | None = Field(default=None, gt=0, le=100)
    depth_ft: float | None = Field(default=None, gt=0, le=20)
    include_pencil: bool = True
    propose: bool = False


@router.post("/api/projects/{project_id}/canvas/concrete-card")
async def concrete_card(project_id: str, body: ConcreteCardBody, request: Request) -> dict:
    """The concrete card's quantities for one pour condition (suites/concrete), as the canvas card figures them."""
    from suites import concrete
    _guard(project_id, request)
    ann = await run_in_threadpool(_annotations, project_id)
    cond = _pick(ann, body.condition, "condition")
    scale = _Scale(project_id, ann)
    area = _shapes(ann, cond, body.include_pencil, ("floor_area", "deduct"))
    runs = _shapes(ann, cond, body.include_pencil, ("linear",))
    counted = _shapes(ann, cond, body.include_pencil, ("count",))
    depth_ft = float(((cond.get("params") or {}).get("depth_ft")) or 0) or None
    kind = body.kind or ("pad" if cond.get("measure_kind") in ("count", "each") or (counted and not area)
                         else "footing" if runs and not area else "placement" if depth_ft and depth_ft > 1 else "slab")
    needs: list[dict] = []
    bar = {k: getattr(body, k) for k in ("bar_size", "spacing_x_in", "spacing_y_in", "lap_pct", "bars")}
    sources: dict[str, Any] = {}
    inp: dict | None = None
    if kind in ("slab", "placement"):
        area_sf = max(0.0, _x(cond, _measure("area", area, scale)))
        perimeter = _x(cond, sum(_perimeter_lf(s, scale) for s in area if s.get("measure_role") != "deduct"))
        form_perimeter = _x(cond, sum(_perimeter_lf(s, scale) for s in area))        # a hole is formed too
        thickness = body.thickness_in or (depth_ft * 12 if depth_ft else None)
        sources.update(area_sf=_source(cond, area, area_sf, _mnote(cond)), perimeter_lf=_source(cond, area, perimeter))
        if area_sf <= 0:
            needs.append({"what": "area", "why": f"{_label(cond)} has no measured area"})
        if not thickness:
            needs.append({"what": "thickness" if kind == "slab" else "depth",
                          "why": "from the section or slab / footing schedule (or the condition's depth); never guessed"})
        if area_sf > 0 and thickness:
            inp = {"kind": kind, "area_sf": area_sf, "perimeter_lf": perimeter, "form_perimeter_lf": form_perimeter, "thickness_in": thickness}
    elif kind == "footing":
        run_lf = _x(cond, _measure("run", runs, scale))
        depth_in = body.depth_in or (depth_ft * 12 if depth_ft else None)
        sources["run_lf"] = _source(cond, runs, run_lf, _mnote(cond))
        if run_lf <= 0:
            needs.append({"what": "run", "why": f"{_label(cond)} has no measured run: draw the footing as a line"})
        if not (body.width_in and depth_in):
            needs.append({"what": "footing width and depth", "why": "from the footing schedule or section"})
        if run_lf > 0 and body.width_in and depth_in:
            inp = {"kind": kind, "run_lf": run_lf, "width_in": body.width_in, "depth_in": depth_in}
    else:
        n = _x(cond, _measure("count", counted, scale))
        depth = body.depth_ft or depth_ft
        sources["count"] = _source(cond, counted, n, _mnote(cond))
        if n <= 0:
            needs.append({"what": "count", "why": f"{_label(cond)} has no counted pads"})
        if not (body.length_ft and body.width_ft and depth):
            needs.append({"what": "pad length, width and depth", "why": "from the footing schedule"})
        if n > 0 and body.length_ft and body.width_ft and depth:
            inp = {"kind": kind, "count": n, "length_ft": body.length_ft, "width_ft": body.width_ft, "depth_ft": depth}
    out: dict[str, Any] = {"tool": "concrete_card", "condition": _label(cond), "kind": kind, "sources": sources, "needs_you": needs}
    if inp is None:
        out.update(status="needs_input", next="Give what needs_you names (from the documents or the person) and call again.")
        return _finish(out, None, body.propose, "row")
    q = concrete.quantities({**inp, "waste_pct": body.waste_pct, **bar})
    if body.waste_pct is None:
        needs.append({"what": "pour waste", "why": "none given: 0% carried; the company's or the spec's waste"})
    if q.get("rebar") and body.lap_pct is None:
        needs.append({"what": "lap", "why": "none given: 0% carried; laps per the spec"})
    needs += [{"what": "bar size", "why": t} for t in q["not_figured"]]
    out.update(quantities=q, next=("Report the CY ordered with its waste, the rebar LF (and weight), forms, vapor retarder and finish, "
                                   "and every needs_you item." + ("" if body.propose else " propose:true writes them as pending rows.")))
    writes = None
    if body.propose:
        writes = [await run_in_threadpool(_propose_rows, project_id, cond["id"], "concrete", "concrete_card", concrete.rows(q),
                                          {k: v for k, v in {**inp, "waste_pct": body.waste_pct, **bar}.items() if v is not None})]
    return _finish(out, writes, body.propose, "row")
