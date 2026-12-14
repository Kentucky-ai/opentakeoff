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
import re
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


def _pick_trade(ann: dict, ref: str, which: str, trades: tuple[str, ...]) -> dict:
    """_pick, refusing a condition booked to another trade (MCP audit 2026-12-02: a rollup ran on a wall condition).
    A condition with no trade of its own is taken as named."""
    from overlap_guard import trade_of
    hit = _pick(ann, ref, which)
    if str(hit.get("trade") or hit.get("work_package_id") or "").strip() and trade_of(hit) not in trades:
        raise HTTPException(422, f"{which}: {_label(hit)!r} is a {trade_of(hit)} condition, not {' / '.join(trades)}: "
                                 "pass a condition of this trade")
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
    field = _find(ann, body.condition)
    missing_field = []
    if field is None:
        # roof_takeoff with no sheet reaches this tool (review 2026-12-03: a bare 422 "no condition 'RF-FIELD'"): it says
        # what it needs instead. Measuring needs no condition when the plan area is stated; rows land only on one.
        tags = ", ".join(t for t in (c.get("finish_tag") for c in ann.get("conditions") or []) if t) or "(none)"
        what = (f"no roof field condition {body.condition!r} (tags: {tags}). Trace the roof's plan area under an area "
                f"condition {body.condition} (measure_polygon / propose_takeoff with condition {body.condition}) and its "
                "edges as linear runs under RF-EAVE, RF-RAKE, RF-RIDGE, RF-HIP, RF-VALLEY, or state plan_sf and the edge "
                "lengths (eave, rake, ridge, hip, valley); roof_takeoff with sheet_id reads the roof plan with the Plan Indexer")
        if body.propose:
            raise HTTPException(422, "condition: " + what)
        missing_field = [{"what": "roof field condition", "why": what}]
    scale = _Scale(project_id, ann)
    pitch = tm.parse_pitch(body.pitch) if body.pitch is not None else _cond_pitch(field)
    if pitch is None:
        return {"status": "needs_pitch", "condition": _label(field), "proposed_count": 0,
                "needs_you": [{"what": "roof pitch", "why": (f"{body.pitch!r} is not a pitch this tool reads" if body.pitch is not None
                                                             else "no pitch given and the field condition carries none")}]
                + missing_field,
                "next": ("Read the slope callout on the roof plan or sections (6/12, 1/4\" per ft) and call again with pitch; "
                         "none printed: raise an RFI. Never guess a pitch.")}
    shapes = _shapes(ann, field, body.include_pencil, ("floor_area", "deduct"))
    plan_sf = body.plan_sf if body.plan_sf is not None else _x(field, _measure("area", shapes, scale))
    sources: dict[str, Any] = {"plan_sf": {"stated": True, "value": body.plan_sf} if body.plan_sf is not None
                               else _source(field, shapes, plan_sf, _mnote(field))}
    edges, needs = {}, list(missing_field)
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
    if plan_sf <= 0 and field is not None:
        needs.append({"what": "roof area", "why": f"{_label(field)} has no measured roof area"
                      + ("" if body.include_pencil else " (pending shapes were left out: include_pencil)")})
    q = tm.roof_quantities(pitch, plan_sf, edges, body.waste_pct,
                           body.ice_water.model_dump(exclude_none=True) if body.ice_water else None)
    out = {"tool": "roof_accessories", "condition": _label(field) or body.condition, "quantities": q, "sources": sources, "needs_you": needs,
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
    # A stated area with no stated perimeter: the condition's shapes are not the area the caller gave (MCP audit
    # 2026-12-02: 2,456 LF of wall angle for a stated 673 SF), so wall angle is left for the caller to state.
    perim_unknown = body.area_sf is not None and body.perimeter_lf is None
    perim = body.perimeter_lf if body.perimeter_lf is not None else 0.0 if perim_unknown else _x(cond, sum(
        _perimeter_lf(s, scale) for s in shapes if s.get("measure_role") != "deduct"))
    try:
        q = tm.ceiling_quantities(area, perim, mod["w_ft"], mod["l_ft"], body.hanger_spacing_ft, body.main_piece_ft,
                                  body.waste_pct)
    except ValueError as e:
        raise HTTPException(422, f"module: {e}") from e
    # never "run ceiling_takeoff first": ceiling_takeoff with a module IS this grid (review 2026-12-03: a loop). Say what
    # gives the area: traced ceiling areas under the condition, or the area and perimeter stated
    needs = [] if area > 0 else [{"what": "ceiling area", "why": (
        f"{_label(cond)} has no measured area yet. Trace the lay-in areas under it (measure_polygon or propose_takeoff "
        f"with condition {_label(cond)}; ceiling_takeoff with sheet_id alone reads the plan's rooms with the Plan Indexer), "
        "or pass area_sf and perimeter_lf as the documents state them, then call again")}]
    if perim_unknown:
        q["wall_angle_lf"] = None
        q.setdefault("not_figured", []).append("wall angle (area_sf was stated: pass perimeter_lf too)")
        needs.append({"what": "ceiling perimeter", "why": "area_sf was stated without perimeter_lf, so wall angle is not figured"})
    out = {"tool": "ceiling_grid", "condition": _label(cond), "module": mod, "quantities": q, "needs_you": needs,
           "sources": {"area_sf": {"stated": True, "value": body.area_sf} if body.area_sf is not None else _source(cond, shapes, area, _mnote(cond)),
                       "perimeter_lf": {"stated": True, "value": body.perimeter_lf} if body.perimeter_lf is not None
                       else {"not_figured": True} if perim_unknown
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


_ELECTRICAL = ("electrical", "low voltage", "fire alarm")
_PLUMBING = ("plumbing", "mechanical", "fire sprinkler")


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
        c = _pick_trade(ann, r.condition, "runs.condition", _ELECTRICAL)
        shapes = _shapes(ann, c, body.include_pencil, ("linear",))
        conds[_label(c)] = (c, "run")
        runs.append({"tag": _label(c), "conduit_lf": _measure("run", shapes, scale) * _multiplier(c),
                     "conductors": r.conductors, "sets": r.sets, "slack_pct": r.slack_pct})
    for ref in body.devices:
        c = _pick_trade(ann, ref, "devices", _ELECTRICAL)
        conds[_label(c)] = (c, "device")
        devs.append({"tag": _label(c), "ea": int(_measure("count", _shapes(ann, c, body.include_pencil, ("count",)), scale)) * _multiplier(c)})
    for f in body.fixtures:
        c = _pick_trade(ann, f.condition, "fixtures.condition", _ELECTRICAL)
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
        c = _pick_trade(ann, p.condition, "pipes.condition", _PLUMBING)
        conds[_label(c)] = c
        pipes.append({"tag": _label(c), "lf": _measure("run", _shapes(ann, c, body.include_pencil, ("linear",)), scale) * _multiplier(c),
                      "hanger_every_ft": p.hanger_every_ft, "fittings_per_100_lf": p.fittings_per_100_lf, "insulate": p.insulate})
    for f in body.fixtures:
        c = _pick_trade(ann, f.condition, "fixtures.condition", _PLUMBING)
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
    kind: str | None = Field(default=None, pattern="^(slab|placement|footing|pad|wall)$")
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
    # OpenTakeoff #662 (concrete_takeoff, Asish Kumar): cast walls, splice laps on a bar stock, welded wire, base course, metric
    height_ft: float | None = Field(default=None, gt=0, le=60)
    curtains: int | None = Field(default=None, ge=1, le=2)
    lap_in: float | None = Field(default=None, ge=0, le=240)
    stock_ft: float | None = Field(default=None, gt=0, le=60)
    mesh_roll_width_ft: float | None = Field(default=None, gt=0, le=20)
    mesh_lap_in: float | None = Field(default=None, ge=0, le=60)
    base_depth_in: float | None = Field(default=None, gt=0, le=48)
    metric: bool = False
    include_pencil: bool = True
    propose: bool = False


_WALL_TAG = re.compile(r"^C-?WALL", re.I)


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
    surface = _shapes(ann, cond, body.include_pencil, ("surface_area",))
    depth_ft = float(((cond.get("params") or {}).get("depth_ft")) or 0) or None
    kind = body.kind or ("pad" if cond.get("measure_kind") in ("count", "each") or (counted and not area and not surface)
                         else "wall" if surface or (_WALL_TAG.match(str(cond.get("finish_tag") or "")) and runs and not area)
                         else "footing" if runs and not area else "placement" if depth_ft and depth_ft > 1 else "slab")
    needs: list[dict] = []
    bar = {k: getattr(body, k) for k in ("bar_size", "spacing_x_in", "spacing_y_in", "lap_pct", "bars", "lap_in", "stock_ft")}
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
    elif kind == "wall":
        # a cast wall (OpenTakeoff #662 C-WALL): surface runs at the wall height, faces traced on an elevation, or plain runs x
        # height_ft; deducts come off. Rebar edges per face: 2 x (length + height).
        face_sf, rebar_perim = 0.0, 0.0
        for s in surface:
            c = s.get("computed") or {}
            length = float(c.get("perimeter_lf") or 0) or _run_lf(s, scale)
            a = float(c.get("area_sf") or 0) or length * float(s.get("height_ft") or 0)
            face_sf += a
            rebar_perim += 2 * (length + (a / length if length > 0 else 0))
        faces = [s for s in area if s.get("measure_role") != "deduct"]
        face_sf += sum(_plan_sf(s, scale) for s in faces) - sum(_plan_sf(s, scale) for s in area if s.get("measure_role") == "deduct")
        rebar_perim += sum(_perimeter_lf(s, scale) for s in faces)
        run_lf = _measure("run", runs, scale)
        if runs and not body.height_ft:
            needs.append({"what": "wall height", "why": f"{_label(cond)} is drawn as runs: height_ft from the wall section; never guessed"})
        elif runs:
            face_sf += run_lf * body.height_ft
            rebar_perim += sum(2 * (_run_lf(s, scale) + body.height_ft) for s in runs)
        face_sf, rebar_perim = max(0.0, _x(cond, face_sf)), _x(cond, rebar_perim)
        thickness = body.thickness_in or (depth_ft * 12 if depth_ft else None)
        sources["area_sf"] = _source(cond, surface + area + runs, face_sf, _mnote(cond))
        if face_sf <= 0 and not (runs and not body.height_ft):
            needs.append({"what": "wall", "why": f"{_label(cond)} has no wall measured: surface runs, elevation faces, or runs with height_ft"})
        if not thickness:
            needs.append({"what": "thickness", "why": "the wall thickness from the section or wall schedule (or the condition's depth); never guessed"})
        if face_sf > 0 and thickness:
            inp = {"kind": kind, "area_sf": face_sf, "perimeter_lf": rebar_perim, "rebar_perimeter_lf": rebar_perim,
                   "thickness_in": thickness, "curtains": body.curtains}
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
    slab_extra = {k: getattr(body, k) for k in ("mesh_roll_width_ft", "mesh_lap_in", "base_depth_in")} if kind == "slab" else {}
    if (body.mesh_roll_width_ft is None) != (body.mesh_lap_in is None) and kind == "slab":
        needs.append({"what": "welded wire", "why": "needs both mesh_roll_width_ft and mesh_lap_in (the side lap): not figured"})
    try:
        q = concrete.quantities({**inp, "waste_pct": body.waste_pct, **bar, **slab_extra})
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    if body.lap_in is not None and body.lap_pct is not None:
        needs.append({"what": "lap", "why": f"both lap_pct and lap_in given: the {body.lap_in:g} in splice is used"})
    if q.get("lap_splice") and body.stock_ft is None:
        needs.append({"what": "bar stock", "why": "none given: 20 ft bars carried (suite allowance) for the splice count"})
    if body.waste_pct is None:
        needs.append({"what": "pour waste", "why": "none given: 0% carried; the company's or the spec's waste"})
    if q.get("rebar") and body.lap_pct is None and body.lap_in is None:
        needs.append({"what": "lap", "why": "none given: 0% carried; laps per the spec"})
    needs += [{"what": "bar size", "why": t} for t in q["not_figured"]]
    if body.metric:
        out["metric"] = concrete.metric(q)
    out.update(quantities=q, next=("Report the CY ordered with its waste, the rebar LF (and weight), forms, vapor retarder and finish, "
                                   "and every needs_you item." + ("" if body.propose else " propose:true writes them as pending rows.")))
    writes = None
    if body.propose:
        writes = [await run_in_threadpool(_propose_rows, project_id, cond["id"], "concrete", "concrete_card", concrete.rows(q),
                                          {k: v for k, v in {**inp, "waste_pct": body.waste_pct, **bar, **slab_extra}.items() if v is not None})]
    return _finish(out, writes, body.propose, "row")


# ── masonry (OpenTakeoff #663, masonry_takeoff, ported as the masonry card) ─────────────────

class MasonryCardBody(BaseModel):
    condition: str
    unit: str | None = Field(default=None, max_length=40)
    joint_in: float | None = Field(default=None, ge=0, le=1)
    joint_mm: float | None = Field(default=None, ge=0, le=25)
    metric: bool = False
    waste_pct: float | None = Field(default=None, ge=0, le=50)
    mortar_cf_per_100_units: float | None = Field(default=None, gt=0, le=100)
    height_ft: float | None = Field(default=None, gt=0, le=100)
    height_m: float | None = Field(default=None, gt=0, le=30)
    joint_reinf_spacing_in: float | None = Field(default=None, gt=0, le=96)
    joint_reinf_spacing_mm: float | None = Field(default=None, gt=0, le=2400)
    vertical_bar_spacing_in: float | None = Field(default=None, gt=0, le=240)
    vertical_bar_spacing_mm: float | None = Field(default=None, gt=0, le=6000)
    grout_spacing_in: float | None = Field(default=None, gt=0, le=240)
    grout_spacing_mm: float | None = Field(default=None, gt=0, le=6000)
    grout_cell_area_in2: float | None = Field(default=None, gt=0, le=200)
    grout_cell_area_mm2: float | None = Field(default=None, gt=0, le=130000)
    lintel_bearing_in: float | None = Field(default=None, ge=0, le=48)
    lintel_bearing_mm: float | None = Field(default=None, ge=0, le=1200)
    view_rotation_deg: float = Field(default=0, ge=-180, le=180)
    openings_condition: str | None = Field(default="M-OPEN", max_length=200)
    lintels: list[str] = Field(default_factory=list, max_length=20)
    bond_beams: str | None = Field(default="M-BB", max_length=200)
    control_joints: str | None = Field(default="M-CJ", max_length=200)
    include_pencil: bool = True
    propose: bool = False


def _in_or_mm(body: MasonryCardBody, name: str, factor: float = 25.4) -> float | None:
    """A length the call states in inches (name_in) or, with metric, in mm (name_mm); inches."""
    v = getattr(body, f"{name}_in", None)
    mm = getattr(body, f"{name}_mm", None)
    return v if v is not None else (mm / factor if mm is not None else None)


@router.post("/api/projects/{project_id}/canvas/masonry-card")
async def masonry_card(project_id: str, body: MasonryCardBody, request: Request) -> dict:
    """The masonry card's quantities for one wall condition (suites/masonry), as the canvas card figures them."""
    from suites import masonry
    _guard(project_id, request)
    ann = await run_in_threadpool(_annotations, project_id)
    cond = _pick(ann, body.condition, "condition")
    scale = _Scale(project_id, ann)
    n = _multiplier(cond)
    needs: list[dict] = []
    face = masonry.parse_unit(body.unit, body.metric) if body.unit else None
    if not body.unit:
        needs.append({"what": "unit", "why": ("the unit face from the plans or the wall type, as printed: \"16x8\" (nominal, joint included), "
                                              "\"400x200\" with metric:true; never guessed")})
    elif face is None:
        needs.append({"what": "unit", "why": f"cannot read unit {body.unit!r}: give it as the plans print it, \"16x8\" or \"400x200mm\""})
    joint = body.joint_in if body.joint_in is not None else (body.joint_mm / 25.4 if body.joint_mm is not None else None)
    if face and joint:
        face = {**face, "length_in": face["length_in"] + joint, "height_in": face["height_in"] + joint}
    if face and face["mm"] and face["length_in"] < 2:
        needs.append({"what": "unit", "why": f"{body.unit!r} reads as a {face['length_in'] * 25.4:g} mm long unit: if it is in inches, say \"16x8in\" or drop metric"})
        face = None
    if face and not face["mm"] and face["length_in"] > 48:
        needs.append({"what": "unit", "why": f"{body.unit!r} reads as a {face['length_in']:g} in long unit: if it is in mm, say \"400x200mm\" or metric:true"})
        face = None
    height = body.height_ft if body.height_ft is not None else (body.height_m / masonry.M_PER_FT if body.height_m is not None else None)
    spacing = _in_or_mm(body, "joint_reinf_spacing")
    bar = _in_or_mm(body, "vertical_bar_spacing")
    gs = _in_or_mm(body, "grout_spacing")
    ga = body.grout_cell_area_in2 if body.grout_cell_area_in2 is not None else (
        body.grout_cell_area_mm2 / 645.16 if body.grout_cell_area_mm2 is not None else None)
    if (gs is None) != (ga is None):
        needs.append({"what": "grout", "why": "grout needs both the grouted cell spacing and each cell's area (unit data)"})
    bearing = _in_or_mm(body, "lintel_bearing")
    follows = spacing is not None or bar is not None or (gs is not None and ga is not None)

    walls = _shapes(ann, cond, body.include_pencil, ("surface_area", "floor_area", "deduct"))
    gross, finish_open_sf, runs, widths, faces, opens, unscaled = 0.0, 0.0, [], [], [], [], []
    for s in walls:
        c = s.get("computed") or {}
        role = s.get("measure_role")
        if role == "surface_area":
            length = float(c.get("perimeter_lf") or 0) or _run_lf(s, scale)
            h = float(s.get("height_ft") or 0)
            g = c.get("wall_sf")
            if g is None:
                g = float(c["area_sf"]) + float(c.get("openings_sf") or 0) if c.get("area_sf") is not None else length * h
            g = float(g or 0)
            h = h or (g / length if length > 0 else 0)
            gross += g
            finish_open_sf += float(c.get("openings_sf") or 0)
            widths += [float(o["w_ft"]) for o in c.get("openings") or [] if isinstance(o, dict) and o.get("w_ft")]
            runs.append({"length_lf": length, "height_ft": h})
        elif role == "floor_area":
            a = _plan_sf(s, scale)
            gross += a
            ring = _ring_ft(s, scale)
            if ring and len(ring) >= 3:
                faces.append((s.get("sheet_id"), ring))
            if follows and height:
                runs.append({"length_lf": a / height, "height_ft": height})
        else:
            opens.append(s)
    open_cond = _find(ann, body.openings_condition) if body.openings_condition and body.openings_condition.lower() != "none" else None
    if open_cond is not None and open_cond.get("id") != cond.get("id"):
        opens += _shapes(ann, open_cond, body.include_pencil, ("floor_area", "deduct"))
    opening_sf = finish_open_sf + sum(_plan_sf(s, scale) for s in opens)
    full = 0
    for s in opens:
        ring = _ring_ft(s, scale)
        if not ring or len(ring) < 3:
            unscaled.append(s.get("id"))
            continue
        on_sheet = [f for sh, f in faces if sh == s.get("sheet_id")]
        if masonry.opening_reaches_wall_top(ring, on_sheet, body.view_rotation_deg) is True:
            full += 1
        else:
            widths.append(masonry.opening_width(ring, body.view_rotation_deg))
    if follows and any(s.get("measure_role") == "floor_area" for s in walls) and not height:
        needs.append({"what": "height", "why": (f"{_label(cond)} holds a face traced as an area: give height_ft (the wall height from the section) "
                                                "for the reinforcing, bars and grout that follow it")})
    if gross <= 0:
        needs.append({"what": "wall", "why": f"{_label(cond)} has no wall measured: trace surface runs at the wall height, or the faces on an elevation"})
    sources = {"gross_sf": _source(cond, [s for s in walls if s.get("measure_role") != "deduct"], gross * n, _mnote(cond)),
               "openings_sf": {"condition": _label(open_cond) or None, "shapes": len(opens), "value": tm.r2(opening_sf * n),
                               "note": "deducts on the wall condition, the openings condition's areas, and openings a run already carries"}}
    out: dict[str, Any] = {"tool": "masonry_card", "condition": _label(cond), "sources": sources, "needs_you": needs}
    if face is None or gross <= 0 or any(x["what"] in ("height", "grout") for x in needs):
        out.update(status="needs_input", next="Give what needs_you names (from the documents or the person) and call again.")
        return _finish(out, None, body.propose, "row")
    try:
        q = masonry.quantities({"gross_sf": gross * n, "openings_sf": opening_sf * n, "unit_length_in": face["length_in"],
                                "unit_height_in": face["height_in"], "waste_pct": body.waste_pct,
                                "mortar_cf_per_100_units": body.mortar_cf_per_100_units,
                                "runs": [{"length_lf": r["length_lf"] * n, "height_ft": r["height_ft"]} for r in runs],
                                "joint_reinf_spacing_in": spacing, "vertical_bar_spacing_in": bar,
                                "grout_spacing_in": gs, "grout_cell_area_in2": ga,
                                "opening_widths_ft": widths * n, "full_height_openings": full * n, "lintel_bearing_in": bearing})
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    if not q["net_sf"] > 0:
        needs.append({"what": "openings", "why": f"{_label(cond)} has no wall face left after its openings: check the openings sit on this wall"})
        out.update(status="needs_input", quantities=q)
        return _finish(out, None, body.propose, "row")
    if body.waste_pct is None:
        needs.append({"what": "unit waste", "why": "none given: the 5% suite allowance is carried; the company's or the spec's waste"})
    if unscaled:
        needs.append({"what": "sheet scale", "why": f"{len(unscaled)} opening(s) have no usable scale: their SF is deducted, their lintels are not figured",
                      "shape_ids": unscaled[:50]})
    lf = lambda ref: _x(_find(ann, ref), _measure("linear", _shapes(ann, _find(ann, ref), body.include_pencil, ("linear",)), scale)) if ref and _find(ann, ref) else 0.0   # noqa: E731
    out["bond_beam_lf"], out["control_joint_lf"] = tm.r2(lf(body.bond_beams)), tm.r2(lf(body.control_joints))
    if body.lintels:
        counted = 0
        for ref in body.lintels:
            lc = _pick(ann, ref, "lintels")
            counted += int(_x(lc, _measure("count", _shapes(ann, lc, body.include_pencil, ("count",)), scale)))
        take = len(widths) * n
        out.update(lintels_counted=counted, openings_taking_lintels=take)
        if counted != take:
            needs.append({"what": "lintels", "why": (f"{counted} lintels counted against {take} openings that take one: settle the difference "
                                                     "(a lintel over a pair of openings, an opening not traced) before the counts go out")})
    out["quantities"] = q
    if body.metric:
        out["metric"] = masonry.metric(q)
    out["next"] = ("Report net SF, units per SF, the unit count before and with waste (and its source), mortar, reinforcing, grout, "
                   "lintels, and every needs_you item." + ("" if body.propose else " propose:true writes them as pending rows."))
    writes = None
    if body.propose:
        # the card's own input names: the canvas card reads them back, so it figures the rows this call wrote
        inputs = {k: v for k, v in {"unit": body.unit, "joint": f"{joint:g} in" if joint else None, "waste_pct": body.waste_pct,
                                    "mortar_cf_per_100": body.mortar_cf_per_100_units, "joint_reinf_in": spacing,
                                    "bar_spacing_in": bar, "grout_spacing_in": gs, "grout_cell_in2": ga,
                                    "lintel_bearing_in": bearing, "height_ft": height}.items() if v is not None}
        writes = [await run_in_threadpool(_propose_rows, project_id, cond["id"], "masonry", "masonry_card",
                                          masonry.rows(q, body.unit.strip()), inputs, save_inputs=inputs)]
    return _finish(out, writes, body.propose, "row")


# ── sitework / earthwork (open-source PR #671) ─────────────────────────────

class _Station(BaseModel):
    station: str | float = Field(max_length=40)
    cut_sf: float = Field(ge=0, le=1e6)
    fill_sf: float = Field(ge=0, le=1e6)
    printed_cut_cy: float | None = Field(default=None, ge=0, le=1e7)
    printed_fill_cy: float | None = Field(default=None, ge=0, le=1e7)


class EarthworkBody(BaseModel):
    condition: str
    mode: str | None = Field(default=None, pattern="^(sections|trench|slab_paving|footing)$")
    stations: list[_Station] | None = Field(default=None, max_length=2000)
    h_scale: str | None = Field(default=None, max_length=40)
    v_scale: str | None = Field(default=None, max_length=40)
    eg_condition: str | None = Field(default=None, max_length=80)
    fg_condition: str | None = Field(default=None, max_length=80)
    swell_pct: float | None = Field(default=None, ge=0, le=100)
    shrink_pct: float | None = Field(default=None, ge=0, le=100)
    max_gap_ft: float | None = Field(default=None, gt=0, le=10000)
    width_ft: float | None = Field(default=None, gt=0, le=50)
    depth_ft: float | None = Field(default=None, gt=0, le=50)
    bedding_in: float | None = Field(default=None, ge=0, le=60)
    pipe_od_in: float | None = Field(default=None, ge=0, le=240)
    thickness_in: float | None = Field(default=None, gt=0, le=120)
    base_thickness_in: float | None = Field(default=None, ge=0, le=60)
    tons_per_cy: float | None = Field(default=None, gt=0, le=5)
    working_space_ft: float | None = Field(default=None, ge=0, le=20)
    excavation_depth_ft: float | None = Field(default=None, gt=0, le=50)
    include_pencil: bool = True
    propose: bool = False


def _num_in(v) -> float | None:
    if v in (None, ""):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _section_line_ft(project_id: str, ann: dict, shape: dict, typed: tuple[float, float] | None) -> dict:
    """A section line in feet, [(x_ft, elevation_ft)] with elevation UP (lib/calibration.js lineFeet): the typed section
    scales (feet per paper inch over 144 baseline px per inch), else the sheet's horizontal & vertical axis scales, else
    its one scale. {"error"} when there is none."""
    import sheet_image
    from agent_runtime import calibration as cal
    pts = shape.get("verts_norm") or []
    if len(pts) < 2:
        return {"error": "The line has fewer than two points."}
    sheet = shape.get("sheet_id")
    try:
        w, h, _rot = sheet_image.sheet_page_pt(store.PROJECTS_DIR / project_id / "source", sheet)
    except (FileNotFoundError, IndexError, ValueError):
        return {"error": "the sheet's page could not be read"}
    row = next((s for s in ann.get("sheets") or [] if s.get("sheet_id") == sheet), None) or {}
    if typed:
        ux, uy, how = typed[0] / 144, typed[1] / 144, "typed"
    else:
        ctx = cal.context(row)
        if ctx.get("support") == "orthogonal_axes":
            ux, uy, how = float(ctx["axes"]["units_per_px_x"]), float(ctx["axes"]["units_per_px_y"]), "axes"
        else:
            ux = uy = cal.shape_upp(row, shape)
            how = "uniform"
    if not (ux > 0 and uy > 0):
        return {"error": "the sheet has no scale"}
    return {"points": [(float(x) * w * 2 * ux, -float(y) * h * 2 * uy) for x, y in pts], "how": how}


@router.post("/api/projects/{project_id}/canvas/earthwork-takeoff")
async def earthwork_takeoff(project_id: str, body: EarthworkBody, request: Request) -> dict:
    """The Sitework card's quantities for one condition (suites/sitework), as the canvas card figures them: an input the
    call leaves out is the one the card keeps on the condition (trade_inputs), so the two agree."""
    from suites import sitework
    _guard(project_id, request)
    ann = await run_in_threadpool(_annotations, project_id)
    cond = _pick(ann, body.condition, "condition")
    ti = cond.get("trade_inputs") or {}
    scale = _Scale(project_id, ann)
    tag = str(cond.get("finish_tag") or "").upper()
    mode = body.mode or ti.get("kind") or (("footing" if ("FTG" in tag or "FOOT" in tag) else "trench") if cond.get("measure_kind") == "linear"
                                           else "slab_paving" if tag.startswith("PV-") else "sections")
    if mode not in sitework.KINDS:
        mode = "sections"
    pick = lambda given, key: given if given is not None else _num_in(ti.get(key))     # noqa: E731
    needs: list[dict] = []
    sources: dict[str, Any] = {}
    out: dict[str, Any] = {"tool": "earthwork_takeoff", "condition": _label(cond), "mode": mode, "sources": sources, "needs_you": needs}
    q = None
    used: dict[str, Any] = {}
    if mode == "sections":
        card_rows = [r for r in ti.get("stations") or [] if isinstance(r, dict)
                     and any(str(r.get(k) if r.get(k) is not None else "").strip() for k in ("station", "cut_sf", "fill_sf", "printed_cut_cy", "printed_fill_cy"))]
        typed_rows = ([s.model_dump(exclude_none=True) for s in body.stations] if body.stations is not None else
                      [{"station": str(r.get("station") or "").strip(), **{k: _num_in(r.get(k)) for k in ("cut_sf", "fill_sf", "printed_cut_cy", "printed_fill_cy")}}
                       for r in card_rows])
        bad = []
        for i, r in enumerate(typed_rows):
            raw = card_rows[i] if body.stations is None else {}
            unread = [k for k in ("cut_sf", "fill_sf", "printed_cut_cy", "printed_fill_cy")
                      if str(raw.get(k) if raw.get(k) is not None else "").strip() and r.get(k) is None]
            negative = [k for k in ("cut_sf", "fill_sf", "printed_cut_cy", "printed_fill_cy") if (r.get(k) or 0) < 0]
            if unread or negative or r.get("cut_sf") is None or r.get("fill_sf") is None:
                bad.append(r)
                needs.append({"what": "end areas", "why": f"station {r.get('station') or '?'}: "
                              + (f"{raw[unread[0]]!r} is not a number" if unread else "an area or CY below 0" if negative
                                 else "both cut and fill end areas (0 where none)")})
        typed_rows = [dict(r, source="typed") for r in typed_rows if r not in bad]
        # traced: EW-EG / EW-FG lines labelled with their station
        hx = (body.h_scale if body.h_scale is not None else str(ti.get("h_scale") or "")).strip()
        vx = (body.v_scale if body.v_scale is not None else str(ti.get("v_scale") or "")).strip()
        fx, fy = (sitework.parse_scale_ft_per_in(hx) if hx else None), (sitework.parse_scale_ft_per_in(vx) if vx else None)
        egc = _find(ann, body.eg_condition or ti.get("eg_condition") or sitework.EG_TAG)
        fgc = _find(ann, body.fg_condition or ti.get("fg_condition") or sitework.FG_TAG)
        eg, fg = _shapes(ann, egc, body.include_pencil, ("linear",)), _shapes(ann, fgc, body.include_pencil, ("linear",))
        traced, lines, blocked = [], [], False
        if eg or fg:
            if (hx and fx is None) or (vx and fy is None) or bool(hx) != bool(vx):
                needs.append({"what": "section scales", "why": f"horizontal {hx or '(none)'!r} and vertical {vx or '(none)'!r}: give both as printed (1\"=10', 1:120) or neither"})
                blocked = True
            else:
                typed = (fx, fy) if fx else None
                groups: dict[float, dict] = {}
                for role, shapes in (("eg", eg), ("fg", fg)):
                    for s in shapes:
                        lab = str(s.get("label") or "").strip()
                        ft = sitework.parse_station(lab)
                        if ft is None:
                            needs.append({"what": "station label", "why": f"a {role.upper()} line ({s.get('id')}) is labelled {lab!r}: give it its station (14+50)"})
                            blocked = True
                            continue
                        g = groups.setdefault(round(ft, 2), {"station": lab, "eg": [], "fg": []})
                        g[role].append(s)
                for key in sorted(groups):
                    g = groups[key]
                    if len(g["eg"]) != 1 or len(g["fg"]) != 1:
                        needs.append({"what": "section lines", "why": f"station {g['station']}: {len(g['eg'])} existing-ground and {len(g['fg'])} proposed-grade lines (one of each)"})
                        blocked = True
                        continue
                    a = await run_in_threadpool(_section_line_ft, project_id, ann, g["eg"][0], typed)
                    b = await run_in_threadpool(_section_line_ft, project_id, ann, g["fg"][0], typed)
                    err = a.get("error") or b.get("error") or (None if a["how"] == b["how"] else "its two lines are on sheets with different scales")
                    area = None if err else sitework.section_areas(a["points"], b["points"])
                    if err or area.get("error"):
                        needs.append({"what": "section lines", "why": f"station {g['station']}: {err or area['error']}"})
                        blocked = True
                        continue
                    lines.append({"station": g["station"], "scale": a["how"], **area})
                    traced.append({"station": g["station"], "cut_sf": area["cut_sf"], "fill_sf": area["fill_sf"], "source": "traced"})
        sources.update(typed_stations=len(typed_rows), traced_stations=lines)
        allst = typed_rows + traced
        if not blocked and not bad and len(allst) < 2:
            needs.append({"what": "stations", "why": "two stations or more: typed end areas, or EW-EG / EW-FG lines labelled with the station"})
        if not blocked and not bad and len(allst) >= 2:
            res = sitework.average_end_area(allst, pick(body.max_gap_ft, "max_gap_ft"), pick(body.swell_pct, "swell_pct"), pick(body.shrink_pct, "shrink_pct"))
            if res.get("errors"):
                needs += [{"what": "stations", "why": e} for e in res["errors"]]
            else:
                q = res
                needs += [{"what": "station gap", "why": f"no volume between {s['from_station']} and {s['to_station']}: {s['reason']} (a missing station?)"}
                          for s in res["skipped_segments"]]
                if pick(body.shrink_pct, "shrink_pct") is None and res["totals"]["fill_ccy"] > 0:
                    needs.append({"what": "shrink", "why": "none given: 0% carried; the geotechnical report's shrink"})
                used = {"stations": len(allst), "max_gap_ft": pick(body.max_gap_ft, "max_gap_ft"), "swell_pct": pick(body.swell_pct, "swell_pct"),
                        "shrink_pct": pick(body.shrink_pct, "shrink_pct"), "h_scale": hx or None, "v_scale": vx or None}
    elif mode in ("trench", "footing"):
        runs = _shapes(ann, cond, body.include_pencil, ("linear",))
        run = _x(cond, _measure("run", runs, scale))
        sources["run_lf"] = _source(cond, runs, run, _mnote(cond))
        wk, dk = ("tr_width_ft", "tr_depth_ft") if mode == "trench" else ("ftg_width_ft", "ftg_depth_ft")
        w, d = pick(body.width_ft, wk), pick(body.depth_ft, dk)
        if run <= 0:
            needs.append({"what": "run", "why": f"{_label(cond)} has no measured run: draw it as a line"})
        if not (w and d):
            needs.append({"what": "width and depth", "why": "from the trench detail" if mode == "trench" else "from the footing schedule or section"})
        if run > 0 and w and d:
            if mode == "trench":
                used = {"tr_width_ft": w, "tr_depth_ft": d, "bedding_in": pick(body.bedding_in, "bedding_in") or 0,
                        "pipe_od_in": pick(body.pipe_od_in, "pipe_od_in") or 0, "swell_pct": pick(body.swell_pct, "swell_pct") or 0}
                q = sitework.trench_quantities(run, w, d, used["bedding_in"], used["pipe_od_in"], used["swell_pct"])
            else:
                used = {"ftg_width_ft": w, "ftg_depth_ft": d, "working_space_ft": pick(body.working_space_ft, "working_space_ft") or 0,
                        "excavation_depth_ft": pick(body.excavation_depth_ft, "excavation_depth_ft")}
                q = sitework.footing_quantities(run, w, d, used["working_space_ft"], used["excavation_depth_ft"])
            if q.get("error"):
                needs.append({"what": "dimensions", "why": q["error"]})
                q = None
    else:
        area = _shapes(ann, cond, body.include_pencil, ("floor_area", "deduct"))
        area_sf = max(0.0, _x(cond, _measure("area", area, scale)))
        perim = _x(cond, sum(_perimeter_lf(s, scale) for s in area if s.get("measure_role") != "deduct"))
        sources["area_sf"] = _source(cond, area, area_sf, _mnote(cond))
        if area_sf <= 0:
            needs.append({"what": "area", "why": f"{_label(cond)} has no measured area"})
        else:
            used = {"thickness_in": pick(body.thickness_in, "thickness_in"), "base_thickness_in": pick(body.base_thickness_in, "base_thickness_in"),
                    "tons_per_cy": pick(body.tons_per_cy, "tons_per_cy")}
            q = sitework.slab_paving_quantities(area_sf, perim, used["thickness_in"], used["base_thickness_in"], used["tons_per_cy"])
            if not used["thickness_in"]:
                needs.append({"what": "thickness", "why": "from the paving section: volume and edge forms not figured"})
            if used["base_thickness_in"] and not used["tons_per_cy"]:
                needs.append({"what": "tons per CY", "why": "the aggregate's (supplier or spec): subbase tons not figured"})
    if q is None:
        out.update(status="needs_input", next="Give what needs_you names (from the documents or the person) and call again.")
        return _finish(out, None, body.propose, "row")
    out.update(quantities=q, next=("Report cut and fill SEPARATELY (never one netted figure), the export or import, and every needs_you item."
                                   if mode == "sections" else "Report the quantities and every needs_you item.")
               + ("" if body.propose else " propose:true writes them as pending rows."))
    writes = None
    if body.propose:
        save = {"kind": mode, **{k: v for k, v in used.items() if k not in ("stations",)}}
        writes = [await run_in_threadpool(_propose_rows, project_id, cond["id"], "sitework", "earthwork_takeoff", sitework.rows(mode, q),
                                          {k: v for k, v in {"mode": mode, **used}.items() if v is not None}, save)]
    return _finish(out, writes, body.propose, "row")
