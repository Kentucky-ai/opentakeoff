// THE 3D SCENE for one sheet, from the app's own models — the one entry the 3D view calls.
//
//   floors / base / transitions / posts   lib/scene3d.js (Kevin Murphy's builder, ported + fixed)
//   walls: faces, openings, niches, benches, curbs, trims, KERDI-BAND, wall membranes
//                                         lib/scene3dWalls.js ← lib/wallModel.js
//   roll lanes, seams, pattern ticks      lib/scene3dRolls.js ← lib/rollgoods.js figureRollPlans
//   floor membrane drops + splices        lib/scene3dRolls.js ← lib/membranes.js figureMembranePlans
//   tile                                  lib/scene3dTile.js (laid pieces by contract, else a grout grid)
//
// Read-only: every number on a chip is read off the same model the estimate prices; nothing here
// writes a shape, a condition or a quantity. Pure (no three), so it runs in node for tests.
import { buildScene, bboxGrid, pointInRing2, bbox2, toWorldFt, heightOf, ftIn, isBaseCondition } from "./scene3d.js";
import { buildWallLayer } from "./scene3dWalls.js";
import { buildLaneLayer } from "./scene3dRolls.js";
import { tileGridOf, surfaceLayout, tileLayoutWarnings, clipRegion } from "./scene3dTile.js";
import { chainWallRuns, membraneRows } from "./membranes.js";
import { seamLfForStrips } from "./rollgoods.js";
import { buildStairLayer } from "../suites/flooring/lib/scene3dStairs.js";
import { buildDuctLayer } from "./scene3dDucts.js";
import { ceilingGridOf } from "./scene3dCeilings.js";
import { tx } from "../i18n/index.js";

const r2 = (v) => Math.round(v * 100) / 100;
const fmt = (v) => (Math.round(v * 100) / 100).toLocaleString("en-US");

export function buildSplineScene({ shapes, conditions, sheetId, sheet, wallModel = null, rollPlan = null, membranePlan = null, tileLayout = null }) {
  if (!(sheet?.upp > 0)) throw new Error("Set the sheet scale first — 3D is feet-true or nothing.");
  const condById = new Map((conditions || []).map((c) => [c.id, c]));
  const sheetShapes = (shapes || []).filter((s) => s.sheet_id === sheetId);
  const wallRunIds = new Set((wallModel?.walls || []).filter((w) => w.sheet_id === sheetId).flatMap((w) => w.runIds || []));
  const base = buildScene({ shapes: sheetShapes, conditions, sheet, wallRunIds });
  // stairs stand up as steps (the stair card's own counts), not as a flat floor slab
  const stairs = buildStairLayer({ shapes: sheetShapes, conditions, sheet, sheetId });
  if (stairs.stairIds.size) base.slabs = base.slabs.filter((s) => !(s.kind === "floor" && stairs.stairIds.has(s.shapeId)));
  // HVAC: duct runs stand up at their bottom-of-duct height, sized and coloured by system, not as flush floor strips
  const hvac = buildDuctLayer({ shapes: sheetShapes, conditions, sheet, sheetId });
  if (hvac.ductIds.size) base.ribbons = base.ribbons.filter((r) => !hvac.ductIds.has(r.shapeId));
  const floorSlabs = base.slabs.filter((s) => s.kind === "floor");
  const slabBySrc = new Map(floorSlabs.map((s) => [s.shapeId, s]));
  const grid = bboxGrid(floorSlabs.map((s) => ({ s, bbox: bbox2(s.verts_ft) })));
  const floorTopAt = (x, y) => {
    let top = null;
    for (const { s } of grid.query(x, y)) if (pointInRing2(x, y, s.verts_ft) && !(s.holes_ft || []).some((h) => pointInRing2(x, y, h))) top = Math.max(top ?? 0, s.z1);
    return top;
  };

  // the membrane plan's own wall chains on this sheet (chainWallRuns over the same runs, same order)
  const memConds = new Set((conditions || []).filter((c) => membraneRows(c).length).map((c) => c.id));
  const runsByCond = new Map();
  for (const s of sheetShapes) {
    if (s.measure_role !== "surface_area" || !memConds.has(s.condition_id)) continue;
    const c = condById.get(s.condition_id), h = heightOf(s, c);
    const pts = toWorldFt(s.verts_norm, sheet).map(([x, y]) => ({ x, y }));
    if (pts.length < 2 || !(h > 0)) continue;
    (runsByCond.get(c.id) || runsByCond.set(c.id, []).get(c.id)).push({ id: s.id, condId: c.id, name: s.label || "", pts, heightFt: h, sheet: sheetId });
  }
  const membraneChains = {};
  for (const runs of runsByCond.values()) for (const ch of chainWallRuns(runs)) membraneChains[`wall:${ch.runs[0].id}`] = { pts: ch.pts, closed: ch.closed, runIds: ch.runs.map((r) => r.id), heightFt: ch.runs[0].heightFt };
  const memPlans = membranePlan?.plans || [];
  const walls = buildWallLayer({ model: wallModel, sheetId, conditions, membranePlans: memPlans, membraneChains, tileLayout, floorTopAt });
  const rolls = buildLaneLayer({ plans: rollPlan?.plans || [], sheetId, sheetOf: rollPlan?.sheetOf || {}, slabBySrc, condById });
  const memFloors = buildLaneLayer({ plans: memPlans, sheetId, sheetOf: membranePlan?.sheetOf || {}, slabBySrc, condById, membrane: true });

  // tile on floors: laid pieces when the layout names the floor, else a grout grid off tile_spec
  const floorPieces = [];
  for (const sl of floorSlabs) {
    const cond = condById.get(sl.condId);
    // cut to the slab: its ring minus its holes and the deducts it claimed (the field never runs past the room)
    const laid = tileLayout?.floors?.[sl.shapeId] ? surfaceLayout(tileLayout, "floor", sl.shapeId, clipRegion(sl.verts_ft, sl.holes_ft)) : null;
    if (laid) {
      sl.grout = laid.grout.color;
      const y = sl.z1 + 1 / 384;
      for (const p of laid.pieces) floorPieces.push({ pickId: `shape:${sl.shapeId}`, shapeId: sl.shapeId, condId: sl.condId, color: p.color || cond?.color || "#888", poly3: p.poly.map(([x, z]) => [x, y, z]),
        ...(p.holes ? { holes3: p.holes.map((h) => h.map(([x, z]) => [x, y, z])) } : {}) });
    } else if (tileGridOf(cond)) sl.grid = sl.condId;
  }

  // ── the chips: what each surface IS, off the models ──
  const info = new Map([...walls.info, ...rolls.info, ...memFloors.info, ...stairs.info]);
  const byId = new Map(sheetShapes.map((s) => [s.id, s]));
  const sourceOf = (s) => {
    const o = s.origin || {};
    const who = o.actor ? String(o.actor).replace(/^agent:/, "agent ") : "estimator";
    const how = o.derived ? (o.derived.from_shape_id ? "derived from a room" : o.derived.between_shape_ids || o.derived.between ? "derived between two floors" : "derived") : o.method || "drawn";
    return `${how} · ${who}${o.reviewed === false ? " " + tx("· PENCIL (not accepted)") : ""}`;
  };
  const shapeChip = (s, extraRows = []) => {
    const c = condById.get(s.condition_id) || {};
    const comp = s.computed || {}, m = Math.max(1, Number(c.multiplier) || 1);
    const rows = [["Condition", `${c.finish_tag || "?"}${c.name && c.name !== c.finish_tag ? ` — ${c.name}` : ""} · ${String(c.flooring_type || "").replace(/_/g, " ")}${c.labor_class ? ` / ${c.labor_class}` : ""}`]];
    const role = s.measure_role || "floor_area";
    if (role === "floor_area" || role === "deduct" || role === "surface_area") {
      const sf = Number(comp.area_sf) || 0;
      rows.push(["Measured", `${fmt(sf)} SF${c.flooring_type === "carpet" ? ` (${fmt(sf / 9)} SY)` : ""}${m > 1 ? ` × ${m} = ${fmt(sf * m)} SF` : ""}`]);
      if (comp.perimeter_lf) rows.push(["Perimeter", `${fmt(comp.perimeter_lf)} LF`]);
    } else if (role === "linear") rows.push(["Measured", `${fmt(Number(comp.perimeter_lf ?? comp.length_lf) || 0)} LF${m > 1 ? ` × ${m}` : ""}`]);
    else if (role === "count") rows.push(["Measured", `${comp.count ?? 1} EA${m > 1 ? ` × ${m}` : ""}`]);
    rows.push(...extraRows);
    if (s.origin?.reviewed === true || s.origin?.reviewed === false) rows.push(["Review", s.origin.reviewed ? "Accepted" : "Pending"]);
    rows.push(["Source", sourceOf(s)]);
    return { title: `${c.finish_tag || "?"}${s.label ? ` · ${s.label}` : ""}`, rows, source: `shape ${s.id} on ${sheetId}`, shapeId: s.id };
  };
  for (const chip of info.values()) {
    const s = byId.get(chip.shapeId);
    if (!s) continue;
    if (s.origin?.reviewed === true || s.origin?.reviewed === false) chip.rows.push(["Review", s.origin.reviewed ? "Accepted" : "Pending"]);
    chip.rows.push(["Source", sourceOf(s)]);
  }
  for (const sl of base.slabs) {
    const s = byId.get(sl.shapeId);
    if (!s) continue;
    const c = condById.get(sl.condId) || {};
    const extra = [["Thickness", Number(c.thickness_in) > 0 ? `${c.thickness_in}″` : "nominal (not set)"]];
    if (sl.kind === "ceiling") {
      extra.push(["Ceiling underside", `${ftIn(sl.z0)} AFF · from ${sl.ceiling?.from || "authored elevation_ft"}${sl.ceiling?.allowance ? " — ALLOWANCE" : ""}`]);
      if (sl.ceiling?.hostFt) extra.push(["Soffit", `drops ${ftIn(sl.ceiling.hostFt - sl.z0)} from the ${ftIn(sl.ceiling.hostFt)} ceiling around it`]);
      const cg = ceilingGridOf(c);
      if (cg) extra.push(["Grid", `${cg.sizeText}${cg.assumed ? " (assumed — no size stated)" : ""}`]);
    }
    else if (sl.z0 > 0) extra.push(["Layer", `stacked at ${ftIn(sl.z0)} on the floor under it`]);
    if (sl.claimedDeducts?.length) extra.push(["Holes", `${sl.claimedDeducts.length} same-condition deduct${sl.claimedDeducts.length === 1 ? "" : "s"} (the roll plan bands around them)`]);
    const g = sl.kind === 'floor' ? tileGridOf(c) : null;
    if (g) extra.push(["Tile", `grout grid ${g.sizeText} · ${Math.round(g.jointIn * 1000) / 1000}" joint${g.jointStated ? "" : " (assumed)"} · ${g.pattern}`]);
    if (sl.kind === "excluded") extra.unshift(["Excluded", "a deduct outside any floor of its condition — shown as a red volume"]);
    info.set(`shape:${sl.shapeId}`, shapeChip(s, extra));
  }
  for (const d of hvac.ducts) {
    const s = byId.get(d.shapeId);
    if (!s) continue;
    const sz = d.size ? (d.size.shape === "rect" ? `${d.size.wIn}" × ${d.size.hIn}" rectangular` : `${d.size.dIn}" round`) : "not on the condition (nominal round shown)";
    info.set(`shape:${d.shapeId}`, shapeChip(s, [["Duct", sz], ["System", d.system || "not named"], ["Bottom of duct", `${ftIn(d.z0)} AFF`]]));
  }
  for (const it of [...hvac.panels, ...hvac.boxes]) {
    const s = byId.get(it.shapeId);
    if (s) info.set(`shape:${it.shapeId}`, shapeChip(s, [["At", `${ftIn(it.z ?? it.z0)} AFF`]]));
  }
  for (const rb of base.ribbons) {
    const s = byId.get(rb.shapeId);
    if (!s) continue;
    const c = condById.get(rb.condId) || {};
    const h = heightOf(s, c);
    info.set(`shape:${rb.shapeId}`, shapeChip(s, rb.mode === "flush" ? [["Sits on", `the higher floor, at ${ftIn(rb.z0)}`]]
      : [["Height", h > 0 ? ftIn(h) : isBaseCondition(c) ? "nominal 4\" (not set)" : "nominal (not set)"], ...(rb.kind === "base" ? [["Runs", rb.side === "interior" ? "on its room's side of the wall line" : "on the traced line"]] : [])]));
  }
  for (const p of base.posts) { const s = byId.get(p.shapeId); if (s) info.set(`shape:${p.shapeId}`, shapeChip(s, p.kind === "device" ? [["Mounted at", `${ftIn((p.z0 + p.z1) / 2)} AFF${p.translucent ? " (proposed)" : ""}`]] : [["Height", ftIn(p.z1 - p.z0)]])); }

  // ── drawn vs priced seam LF, per room (the engine's own pairs) ──
  const seamCheck = [];
  for (const plan of rollPlan?.plans || []) {
    const unit = (plan.layout?.strips || []).filter((s) => !s.copy);
    const bySrc = new Map();
    for (const st of unit) if ((rollPlan.sheetOf || {})[st.srcId] === sheetId && slabBySrc.has(st.srcId)) (bySrc.get(st.srcId) || bySrc.set(st.srcId, []).get(st.srcId)).push(st);
    for (const [src, ss] of bySrc) {
      const priced = seamLfForStrips(ss), drawn = r2(rolls.seamLfBySrc.get(src) || 0);
      if (priced > 0 || drawn > 0) seamCheck.push({ shapeId: src, tag: plan.finishTag, priced: r2(priced), drawn, ok: Math.abs(priced - drawn) <= 0.05 });
    }
  }
  const notes = [...base.notes, ...walls.notes, ...stairs.notes, ...hvac.notes];
  const pendingCount = sheetShapes.filter((s) => s.origin?.reviewed === false).length;
  const renderedCounts = new Set([...base.posts.map((p) => p.shapeId), ...hvac.ductIds]);
  const flatCount = sheetShapes.filter((s) => s.measure_role === "count" && !renderedCounts.has(s.id)).length;
  const sheetConditions = new Set(sheetShapes.map((s) => s.condition_id));
  const unmeasuredCount = (conditions || []).filter((c) => sheetConditions.has(c.id)).reduce((n, c) => n + (c.buildup || []).filter((row) => row.basis === "manual" && row.manual_qty == null && !(row.origin?.reviewed === false && row.origin?.op === "add")).length, 0);
  if (pendingCount) notes.unshift({ kind: "pending-review", tag: "", text: tx("{{pendingCount}} unreviewed proposal{{v1}} on this sheet. The 3D preview includes proposals; they are not accepted estimate scope.", { pendingCount, v1: pendingCount === 1 ? " is" : tx("s are") }) });
  if (unmeasuredCount) notes.unshift({ kind: "unmeasured-scope", tag: "", text: tx("{{unmeasuredCount}} quantity row{{v1}} unmeasured. This preview shows measured shapes only.", { unmeasuredCount, v1: unmeasuredCount === 1 ? " is" : tx("s are") }) });
  if (flatCount) notes.push({ kind: "flat-count", tag: "", text: tx("{{flatCount}} count marker{{v1}} no installed height and no 3D object. Review EA quantities on the plan.", { flatCount, v1: flatCount === 1 ? " has" : tx("s have") }) });
  const off = seamCheck.filter((x) => !x.ok);
  if (off.length) notes.push({ kind: "seam-check", tag: "", text: tx("{{length}} room{{v1}}: drawn seam length differs from the priced seam LF (a seam crossing a notch is clipped to the room) — {{map2}}", { length: off.length, v1: off.length === 1 ? "" : "s", map2: off.slice(0, 3).map((x) => `${x.tag} ${x.drawn} vs ${x.priced} LF`).join("; ") }) });
  for (const t of tileLayoutWarnings(tileLayout, { faceIds: walls.faceIds, shapeIds: new Set(floorSlabs.map((s) => s.shapeId)) })) notes.push({ kind: "tile-layout", tag: "", text: t });

  return {
    slabs: base.slabs, ribbons: base.ribbons, posts: base.posts, ceilings: { quads: base.ceilingQuads || [] },
    walls, rolls, membranes: memFloors, floorPieces, info, notes, seamCheck, stairs, hvac,
    elevations: walls.elevations,
    stats: {
      floors: floorSlabs.length, ceilings: base.slabs.filter(s => s.kind === 'ceiling').length, soffits: new Set((base.ceilingQuads || []).map((q) => q.shapeId)).size, ceilingAllowances: base.slabs.filter((s) => s.ceiling?.allowance).length, ribbons: base.ribbons.length, posts: base.posts.length, ducts: hvac.stats.runs, ductLf: hvac.stats.lf, grds: hvac.stats.grds, equipment: hvac.stats.equipment,
      faces: walls.faceIds.size, trims: walls.bars.length, lanes: rolls.stats.lanes, seams: rolls.stats.seams, ticks: rolls.stats.ticks,
      membraneDrops: memFloors.stats.lanes + walls.quads.filter((q) => q.layer === "membrane" && q.pickId?.startsWith("mem:")).length,
      splices: memFloors.stats.splices + walls.lines.filter((l) => l.kind === "splice").length,
      seamLfDrawn: r2(seamCheck.reduce((n, x) => n + x.drawn, 0)), seamLfPriced: r2(seamCheck.reduce((n, x) => n + x.priced, 0)),
    },
  };
}
