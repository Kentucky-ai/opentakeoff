// The ONE role-aware shape-quantity computer — extracted verbatim from
// TakeoffCanvas.recomputeShape so callers that have no mounted panel can
// price a shape too: the load-time quantity heal (a shape that ARRIVES
// without `computed` — the R2 archive recovery restored Mayflower's takeoffs
// as geometry-only — draws fine but reads as 0 SF in every summer and
// silently zeroes its condition's materials), and node tests.
// recomputeShape stays the canvas-side wrapper (panel dims + scale + cond
// lookup); the math lives here, once.
//
// `dims` is the sheet's logical image size — pdf.js viewport at
// RENDER_SCALE, the same frame verts_norm normalizes against. `upp` is that
// sheet's units-per-px at the SAME baseline. `cond` is the shape's condition
// record (surface height / linear thickness defaults).
import { conditionSurfaceHeight } from "./genericConditions.js";
import { requireCalibration } from "./calibration.js";
import { closedMetrics, openLen, polyWithHolesMetrics } from "./geometry.js";
import { minAreaRect } from "./geometry.js";
import { flattenCurve } from "./curve.js";
import { stairMetrics, flightRect } from "./stairs.js";
import { drywallMetrics } from "../suites/drywall/measurement.js";
import { flooringSurfaceMetrics, hasFlooringSurface } from './flooringSurfaceMetrics.js';
import { pitchFactor } from './conditionDefaults.js';

// A pitched condition (roofing, a ramp — audit #80) is drawn in plan; its sloped quantity is the plan quantity × the
// slope factor √(1 + (rise/12)²). The rise rides the condition (pitch_rise, inches per 12) or a generic condition's
// params. Areas and linear runs (rakes, rafters drawn along the fall) take it; walls and counts never do. The plan
// figure stays on the record so the estimate can show both.
const conditionPitch = (cond) => pitchFactor(cond?.pitch_rise ?? cond?.params?.pitch_rise);

// SPDX-License-Identifier: AGPL-3.0-only (linearVerticalFt, ported from Kentucky-ai/opentakeoff 7e3986b; Copyright 2026
// Kentucky AI and the OpenTakeoff contributors; see THIRD-PARTY-NOTICES.md)
/** The vertical legs a linear run carries (open-source #441, ported 2026-11-20): rise and drop in feet. The condition's
 *  rise_ft / drop_ft are the DEFAULTS for its runs and re-flow them live (as thickness does); a run that carries its own
 *  rise_ft or drop_ft overrides that field outright, even to 0 (a run with no drop is a stated fact). Each field resolves
 *  on its own. Negative or non-numeric values read as 0. A DERIVED run (base from a room's perimeter, a transition) is a
 *  floor-level line by construction and never takes a leg. */
export function linearVerticalFt(s, cond) {
  if (isDerivedRun(s)) return { rise: 0, drop: 0 };
  const pick = (own, dflt) => {
    const v = own != null && own !== "" ? Number(own) : Number(dflt);
    return Number.isFinite(v) && v > 0 ? v : 0;
  };
  return { rise: pick(s?.rise_ft, cond?.rise_ft), drop: pick(s?.drop_ft, cond?.drop_ft) };
}

/** A DERIVED run: one made from other takeoff, a base from a room's perimeter (origin.derived.from_shape_id) or a
 *  transition between two floors (between_shape_ids, or the canvas's linked source_shape_ids). An origin.derived object
 *  alone is not that mark: the openings box on an ordinary run wrote origin.derived = { openings_lf } (and left {} once
 *  cleared), and the run lost its rise / drop for good (Linear tool check 2026-12-16: 13.23 plan + 6.56 rise read 11.23
 *  with 2 LF of openings, and 13.23 again at 0). The openings themselves: runOpeningsLf (backend/run_openings.py). */
export function isDerivedRun(s) {
  const d = s?.origin?.derived;
  if (!d || typeof d !== "object") return false;
  const ids = (v) => Array.isArray(v) && v.length > 0;
  return (d.from_shape_id != null && d.from_shape_id !== "") || ids(d.between_shape_ids) || ids(d.source_shape_ids);
}

/** The LF a run's openings take off: the doors a derived base states (origin.derived.openings_lf, also where the openings
 *  box saved them on any run before 2026-12-16) plus the openings typed on an ordinary run (origin.openings.lf). */
export function runOpeningsLf(s) {
  const own = Number(s?.origin?.openings?.lf), derived = Number(s?.origin?.derived?.openings_lf);
  return (Number.isFinite(derived) && derived > 0 ? derived : 0) + (Number.isFinite(own) && own > 0 ? own : 0);
}

/** The openings text the box shows for a run: what was typed, else the LF it took off. */
export function runOpeningsText(s) {
  const own = s?.origin?.openings, d = s?.origin?.derived;
  if (own && Number(own.lf) > 0) return own.text ?? String(own.lf);
  return d?.openings_text ?? d?.openings_lf ?? "";
}

/** The origin a run carries after its openings box is set to `lf` (from `text`): an ordinary run keeps them on
 *  origin.openings and never on origin.derived (that mark is a derived run's: isDerivedRun); a derived base keeps them on
 *  origin.derived.openings_lf, the field derive_base states its doors in. Openings saved on origin.derived of an ordinary
 *  run move off it, and an origin.derived left empty goes. */
export function runOriginWithOpenings(s, lf, text) {
  const origin = { ...(s?.origin || {}) };
  const v = Number(lf) > 0 ? Number(lf) : 0;
  const typed = String(text ?? "").trim();
  if (isDerivedRun(s)) {
    const derived = { ...origin.derived, openings_lf: v, openings_by: "hand", openings_text: typed };
    if (!v) { delete derived.openings_lf; delete derived.openings_by; delete derived.openings_text; }
    return { ...origin, derived };
  }
  if (origin.derived && typeof origin.derived === "object") {
    const { openings_lf, openings_by, openings_text, ...rest } = origin.derived;
    if (Object.keys(rest).length) origin.derived = rest; else delete origin.derived;
  }
  if (v) origin.openings = { lf: v, text: typed, by: "hand" }; else delete origin.openings;
  return origin;
}

/** A run's plan length before its openings come off (no slope, no legs): the most its openings can take. */
export function runGrossPlanLf(s, dims, upp, calibration = null) {
  const d = s?.origin?.derived;
  const origin = { ...(s?.origin || {}), ...(d ? { derived: { ...d, openings_lf: 0 } } : {}) };
  delete origin.openings;
  return computeShapeMetrics({ ...s, rise_ft: 0, drop_ft: 0, origin }, dims, upp, null, calibration).perimeter_lf || 0;
}

/** A run's own legs in words, for its hover card on the canvas (owner decision 2026-11-21, electrical trade check:
 *  a home run's rise / drop was only visible under View › Readout). "" when the run has none. */
export function runLegsText(s, cond, fmt = (ft) => `${Math.round(ft * 100) / 100}′`) {
  if (s?.measure_role !== "linear") return "";
  const { rise, drop } = linearVerticalFt(s, cond);
  return [rise > 0 && `rise ${fmt(rise)}`, drop > 0 && `drop ${fmt(drop)}`].filter(Boolean).join(" · ");
}

/** A run the HVAC model measured along a drawn curve: the model's length over its straight line (a flex run, about 2), set
 *  by the server on origin.hvac.length_factor (hvac_model.length_factor) and applied on every recompute, so the condition
 *  carries the model's length (live 2026-12-14: Flex 18.45 LF on the sheet, 39.1 LF from the model). 1 for any other run. */
export function runLengthFactor(s) {
  const f = Number(s?.origin?.hvac?.length_factor);
  return Number.isFinite(f) && f > 1 && f <= 5 ? f : 1;
}

export function computeShapeMetrics(s, dims, upp, cond, calibration = null) {
  if (calibration) {
    const resolved = requireCalibration({ ...calibration, upp }, s.measure_role || "floor_area", s);
    if (resolved.status === "resolved") {
      upp = resolved.upp;
      if (resolved.axis_upp) {
        if (!dims || ![dims.w, dims.h].every(v => Number.isFinite(v) && v > 0)) throw Error("Axis measurement requires the exact source dimensions.");
        if (cond?.drywall) throw Error("Assisted Drywall needs separate acceptance for axis-calibrated walls.");
        // Transform the measurement frame, never the source geometry. Existing
        // formulas then measure lengths/areas with both physical axis scales.
        dims = { w: dims.w, h: dims.h * (resolved.axis_upp.y / resolved.axis_upp.x) };
        if (!Number.isFinite(dims.h) || dims.h <= 0) throw Error("Axis references cannot produce a finite physical frame.");
      }
    }
  }
  if (s.measure_role === "count") return { count: 1 };
  const pts = (s.verts_norm || []).map(([nx, ny]) => [nx * dims.w, ny * dims.h]);
  const u = upp || 0;
  if (s.measure_role === "surface_area") {
    // the wall keeps the height it was DRAWN at; the condition H is only the
    // default for new traces (and the fallback for legacy shapes without one).
    // An explicit override wins outright — even 0 — so a zeroed wall can't
    // silently recompute at the condition height.
    const fallback = conditionSurfaceHeight(cond);
    if (s.height_override !== true && !Number(s.height_ft) && fallback === null && cond?.parameter_metadata?.height_ft) {
      throw new Error("Wall height needs a resolved parameter in feet.");
    }
    const h = s.height_override === true ? Number(s.height_ft) || 0 : Number(s.height_ft) || fallback || 0;
    if (cond?.drywall) {
      if (cond.trade !== "drywall") throw new Error("Assisted wall inputs belong to a Drywall condition.");
      return drywallMetrics(s, dims, u, h, cond.drywall);
    }
    const LF = openLen(pts) * u;
    if (hasFlooringSurface(s, cond)) return { ...flooringSurfaceMetrics({ ...s, height_ft: h }, dims, u, cond), perimeter_lf: +LF.toFixed(6) };
    // wall_finish_takeoff's door/window openings ride on origin.derived like derive_base's openings_lf — re-subtracted
    // on every recompute so a dragged or rescaled run never reverts to gross
    const openSf = Number(s.origin?.derived?.openings_sf) || 0;
    if (openSf > 0) {
      const gross = LF * h;
      return { area_sf: +Math.max(0, gross - openSf).toFixed(6), perimeter_lf: +LF.toFixed(6), wall_sf: +gross.toFixed(6),
               openings_sf: +Math.min(openSf, gross).toFixed(6), wall_sf_net: +Math.max(0, gross - openSf).toFixed(6),
               ...(Array.isArray(s.computed?.openings) ? { openings: s.computed.openings } : {}) };
    }
    return { area_sf: +(LF * h).toFixed(6), perimeter_lf: +LF.toFixed(6) };
  }
  if (s.measure_role === "linear") {
    // derive_base (#184): a run derived from a room's perimeter carries the
    // stated door openings on origin.derived — a durable claim, re-subtracted
    // on EVERY recompute (load heal, drag, rescale), so the net can never
    // silently revert to the gross boundary the ring itself measures.
    const open = runOpeningsLf(s);
    const along = runLengthFactor(s);
    const LF = Math.max(0, openLen(s.curved ? flattenCurve(pts) : pts) * u * along - open);
    const traced = along !== 1 ? { plan_lf: +(LF / along).toFixed(6), length_factor: along } : {};
    const tIn = Number(cond?.thickness_in) || 0;
    const pf = conditionPitch(cond);
    // a run's length is what the material travels: the plan trace (sloped on a pitched condition) PLUS its vertical
    // legs (a home run drops 8 ft to the panel). perimeter_lf stays the TOTAL every summer reads; plan_lf and
    // vertical_lf ride beside it only when a leg exists, so a flat run's record is byte-for-byte what it was.
    const { rise, drop } = linearVerticalFt(s, cond);
    const vert = rise + drop;
    const legs = vert > 0 ? { vertical_lf: +vert.toFixed(6) } : {};
    if (pf !== 1) {
      const total = LF * pf + vert;
      return { perimeter_lf: +total.toFixed(6), area_sf: tIn > 0 ? +((total * tIn) / 12).toFixed(6) : 0, plan_lf: +LF.toFixed(6), pitch_factor: +pf.toFixed(4), ...legs };
    }
    const total = LF + vert;
    return { perimeter_lf: +total.toFixed(6), area_sf: tIn > 0 ? +((total * tIn) / 12).toFixed(6) : 0, ...(vert > 0 ? { plan_lf: +LF.toFixed(6) } : {}), ...legs, ...traced };
  }
  // #140 — a shape carrying verts_norm_holes (a reconciled cutout) nets its
  // hole(s) out of area and adds their boundary into perimeter, so a later
  // rescale/flip/drag still prices the ACTUAL clipped geometry rather than
  // silently reverting to the un-holed outer ring. No-op for every shape
  // that has never had a cutout reconciled into it.
  const holesPx = (s.verts_norm_holes || []).map((ring) => ring.map(([nx, ny]) => [nx * dims.w, ny * dims.h]));
  const met = holesPx.length ? polyWithHolesMetrics(pts, holesPx) : closedMetrics(pts);
  const out = { area_sf: +(met.area * u * u).toFixed(6), perimeter_lf: +(met.perim * u).toFixed(6) };
  const pf = s.stair ? 1 : conditionPitch(cond);
  if (pf !== 1) { out.plan_sf = out.area_sf; out.area_sf = +(met.area * u * u * pf).toFixed(6); out.pitch_factor = +pf.toFixed(4); }
  // a STAIR flight / landing drawn as a region (lib/stairs.js): its treads, risers, nosing LF,
  // runner SF… ride on computed.stair, re-figured on every drag / rescale like the area
  if (s.stair && typeof s.stair === "object" && s.measure_role !== "deduct" && u > 0) {
    const { warnings, ...m } = stairMetrics(s.stair, flightRect(pts.map(([x, y]) => ({ x: x * u, y: y * u }))));
    out.stair = { ...m, ...(warnings.length ? { warnings: warnings.map((w) => w.code) } : {}) };
  }
  return out;
}

// True when the shape is missing the number its role feeds the summers —
// null/absent ONLY, never 0 (an explicit 0 is a value someone computed, not
// a gap), and only when it carries enough vertices to price honestly (a
// malformed ring stays unpriced rather than guessed).
export function needsMetrics(s) {
  const c = s.computed || {};
  const n = s.verts_norm?.length || 0;
  switch (s.measure_role) {
    case "count": return c.count == null;
    case "floor_area":
    case "deduct": return c.area_sf == null && n >= 3;
    case "surface_area": return c.area_sf == null && n >= 2;
    case "linear": return c.perimeter_lf == null && n >= 2;
    default: return false;
  }
}

/** L × W of a footprint (open-source shapeMetrics/readout, ported 2026-11-20): the smallest rectangle around the ring in
 *  feet, long side first. Exact for a rectangular room; the enclosing box for an L-shape. null without a scale. */
export function shapeLxW(s, dims, upp) {
  if (!upp || !s || !["floor_area", "deduct", "surface_area"].includes(s.measure_role || "floor_area")) return null;
  const pts = (s.verts_norm || []).map(([nx, ny]) => [nx * dims.w * upp, ny * dims.h * upp]);
  return minAreaRect(pts);
}

/** Openings typed on a wall run, in the words an estimator uses: "3x7" (one 3'×7' door), "2@3x7" or "3x7x2" (two of
 *  them), "4x5 + 2@3x7", or a plain square-foot number ("42"). Feet; "×" and "*" read as "x". Returns
 *  { sf, parts: [{ w, h, n, sf }] }, or null when the text is not one of those (the field then keeps what was there). */
export function parseOpenings(text, { linear = false } = {}) {
  // One model for walls and runs (coordination 2026-11-21: "base minus doors" reuses it). On a wall each term is SF:
  // W×H, N@W×H, W×H×N, or plain SF. On a linear run each term is a WIDTH in LF: W, N@W, or W×H / N@W×H (the width
  // counts, the height is ignored), so "2@3" or "2@3x7" takes 6 LF off a base run. lf is always the widths' total.
  const raw = String(text ?? "").trim().toLowerCase().replace(/[×*]/g, "x").replace(/\s+/g, "");
  if (!raw) return { sf: 0, lf: 0, parts: [] };
  const parts = [];
  for (const term of raw.split("+")) {
    let m;
    if ((m = term.match(/^(\d+(?:\.\d+)?)@(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)$/))) parts.push({ w: +m[2], h: +m[3], n: +m[1] });
    else if ((m = term.match(/^(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)(?:x(\d+(?:\.\d+)?))?$/))) parts.push({ w: +m[1], h: +m[2], n: m[3] ? +m[3] : 1 });
    else if (linear && (m = term.match(/^(\d+(?:\.\d+)?)@(\d+(?:\.\d+)?)(?:lf)?$/))) parts.push({ w: +m[2], h: null, n: +m[1] });
    else if (linear && (m = term.match(/^(\d+(?:\.\d+)?)(?:lf)?$/))) parts.push({ w: +m[1], h: null, n: 1 });
    else if (!linear && (m = term.match(/^(\d+(?:\.\d+)?)(?:sf)?$/))) parts.push({ w: null, h: null, n: 1, sf: +m[1] });
    else return null;
  }
  for (const p of parts) if (p.sf == null) p.sf = p.h == null ? 0 : Math.round(p.w * p.h * p.n * 100) / 100;
  const r2 = (v) => Math.round(v * 100) / 100;
  return { sf: r2(parts.reduce((t, p) => t + p.sf, 0)), lf: r2(parts.reduce((t, p) => t + (p.w == null ? 0 : p.w * p.n), 0)), parts };
}
