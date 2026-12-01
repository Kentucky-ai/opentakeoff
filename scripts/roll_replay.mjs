// Replay a SAVED canvas document (takeoff_canvas/annotations.json) through lib/rollgoods.js
// exactly the way the canvas's rollPlan memo does, so a stored cut plan can be reproduced,
// audited and diffed offline. Pure functions; the CLI is scripts/roll_plan_report.mjs and the
// tests are scripts/test_roll_replay.mjs.
//
// Nothing here changes a quantity. It is the ruler every roll-engine phase is measured with:
// replay the snapshot on main, reproduce the stored `roll_plans` to the hundredth, then replay
// the same snapshot on the branch and diff. Client snapshots stay OUT of the repo — the path is
// always an argument.

// The canvas's room model (TakeoffCanvas rollPlan memo): every floor_area shape of a roll-type
// condition on a scaled sheet, its ring in FEET off the sheet's units_per_px and page size.
// dims: { [sheet_id]: [w, h] } canvas px (pt × 2); page: [w, h] for any sheet dims leaves out.
// Returns { rooms, unsized: [sheet_id…] } — a sheet with no size is reported, never guessed.
export function roomsFromAnnotations(ann, { conditions, dims = {}, page = null, isRollType }) {
  const upp = Object.fromEntries((ann.sheets || []).map((s) => [s.sheet_id, s.units_per_px]));
  const byId = new Map((conditions || ann.conditions || []).map((c) => [c.id, c]));
  const rooms = [], unsized = new Set();
  for (const s of ann.shapes || []) {
    const c = byId.get(s.condition_id);
    if (!c || !isRollType(c.flooring_type) || (s.measure_role || "floor_area") !== "floor_area" || !upp[s.sheet_id]) continue;
    const d = dims[s.sheet_id] || page;
    if (!d) { unsized.add(s.sheet_id); continue; }
    const ring = (s.verts_norm || []).map(([x, y]) => ({ x: x * d[0] * upp[s.sheet_id], y: y * d[1] * upp[s.sheet_id] }));
    if (ring.length < 3) continue;
    rooms.push({ id: s.id, condId: c.id, name: s.label || "", ring, areaSf: s.computed?.area_sf || 0, rollLayout: s.roll_layout });
  }
  return { rooms, unsized: [...unsized] };
}

// Apply `--set k=v` patches to every roll condition (optionally only those whose finish tag
// starts with one of `tags`). Numbers and booleans parse; everything else stays a string.
export function parseSetValue(v) {
  if (v === "true") return true;
  if (v === "false") return false;
  return v !== "" && !Number.isNaN(Number(v)) ? Number(v) : v;
}
export function patchConditions(conditions, patch, { isRollType, tags = null } = {}) {
  if (!patch || !Object.keys(patch).length) return conditions;
  const hit = (c) => !tags || tags.some((t) => String(c.finish_tag || "").toUpperCase().startsWith(t.toUpperCase()));
  return conditions.map((c) => (isRollType(c.flooring_type) && hit(c) ? { ...c, roll_setup: { ...(c.roll_setup || {}), ...patch } } : c));
}

// A figured plan against the plan the canvas STORED on its last save (top-level `roll_plans`,
// rollPlanPayload's shape). Compared on what the commit and the estimate read. Returns one row
// per figured plan: { key, tag, fields: [{ field, stored, figured, ok }], ok, stored: bool }.
export const COMPARE_FIELDS = ["order_qty", "order_lf", "plain_lf", "net_qty", "cuts", "seamed_rooms", "rolls", "rooms", "room_copies"];
export function comparePlans(plans, storedPlans, rollPlanPayload) {
  const stored = new Map((storedPlans || []).map((p) => [p.key, p]));
  const seen = new Set();
  const rows = plans.map((p) => {
    const fig = rollPlanPayload(p), st = stored.get(p.key);
    seen.add(p.key);
    if (!st) return { key: p.key, tag: p.finishTag, stored: false, ok: false, fields: [] };
    const fields = COMPARE_FIELDS.filter((f) => f in st).map((f) => {
      const a = st[f], b = fig[f];
      const ok = typeof a === "number" && typeof b === "number" ? Math.abs(a - b) <= 0.005 + 1e-9 : a === b;
      return { field: f, stored: a, figured: b, ok };
    });
    return { key: p.key, tag: p.finishTag, stored: true, ok: fields.every((f) => f.ok), fields };
  });
  // a stored plan the replay no longer produces is a mismatch too (a lost family)
  for (const st of storedPlans || []) {
    if (!seen.has(st.key)) rows.push({ key: st.key, tag: null, stored: true, missing: true, ok: false, fields: [] });
  }
  return rows;
}

// What a roll plan's lanes look like — the numbers a hand-eval reads:
//  • per condition: rooms, ×N, lanes (one unit), seamed rooms, seam LF (one unit and ×N)
//  • SLIVERS / FILLS: a lane of a seamed room (or band) whose COVERAGE is narrower than
//    fillUnderIn — the 3.5" strip a 12'-0" room gets at 1.5" trim, a 6.8" fill in a 12'-3.3"
//    room. Copy 0 only (a ×N unit's lanes are the same lanes).
//  • OFF-COLUMN: a seamed lane of a patterned plan (width repeat Wr > 0) whose SEAM edge does
//    not land on a pattern-column line (k·Wr across the roll), so the seam cannot side-match.
//    Every copy counts — each is a real cut on the roll. Centered accent bands pack freely by
//    design and are skipped.
// Quantities only.
export function auditPlan(plan, { fillUnderIn = 12, seamLfForStrips } = {}) {
  const strips = plan.layout.strips;
  const room = (s) => (s.band != null ? `${s.srcId}#${s.band}` : s.srcId);
  const laneOf = (s) => (s.band != null ? s.bandLane : s.laneIndex || 0);
  const groups = new Map();
  for (const s of strips) { if (!groups.has(room(s))) groups.set(room(s), []); groups.get(room(s)).push(s); }
  const r2 = (v) => Math.round(v * 100) / 100, r1 = (v) => Math.round(v * 10) / 10;

  const fills = [];
  const seamed = [];
  for (const [k, lanes] of groups) {
    if (lanes.length < 2 || lanes[0].copy) continue;
    lanes.sort((a, b) => laneOf(a) - laneOf(b));
    const coverIn = lanes.map((s) => r1((s.coverMax - s.coverMin) * 12));
    seamed.push({ room: k, label: lanes[0].label || "", lanes: lanes.length, coverIn, runFt: r2(lanes[0].runMax - lanes[0].runMin) });
    lanes.forEach((s, i) => { if (coverIn[i] < fillUnderIn - 1e-9) fills.push({ room: k, label: s.label || "", lane: laneOf(s), of: lanes.length, coverIn: coverIn[i] }); });
  }

  const rs = plan.rollSetup || {};
  const Wr = (Number(rs.pattern_repeat_width_in) || 0) / 12;
  const off = [];
  let matchedLanes = 0, offSf = 0;
  if (Wr > 0) {
    const onCol = (v) => Math.abs(v / Wr - Math.round(v / Wr)) < 1e-6;
    for (const [, lanes] of groups) {
      if (lanes.length < 2) continue;
      for (const s of lanes) {
        if (s.centered === "accent") continue;
        matchedLanes++;
        const li = laneOf(s), lw = s.laneMax - s.laneMin;
        const lowOk = li === 0 || onCol(s.cutY), hiOk = li === lanes.length - 1 || onCol(s.cutY + lw);
        if (!(lowOk && hiOk)) {
          off.push({ id: s.id, label: s.label || "", lane: li, of: lanes.length, cutY: r2(s.cutY), widthIn: r1(lw * 12), runFt: r2(s.runMax - s.runMin) });
          offSf += lw * (s.runMax - s.runMin);
        }
      }
    }
  }

  return {
    tag: plan.finishTag, key: plan.key,
    seamedRooms: seamed, fills, fillUnderIn,
    widthRepeatIn: Wr * 12, matchedLanes, offColumn: off, offColumnSf: Math.round(offSf),
    seamLfAllCopies: seamLfForStrips ? seamLfForStrips(strips) : null,
  };
}

// Per condition of a plan: rooms, ×N, net, lanes and seam LF for ONE unit (the commit applies
// ×N to roll_seams) and for all N. rooms = roomsFromAnnotations' output (id → condId).
export function conditionRows(plan, rooms, conditions) {
  const condOfRoom = new Map(rooms.map((r) => [r.id, r.condId]));
  const cById = new Map(conditions.map((c) => [c.id, c]));
  const unit = plan.layout.strips.filter((s) => !s.copy);
  const r1 = (v) => Math.round(v * 10) / 10, r2 = (v) => Math.round(v * 100) / 100;
  return plan.condIds.map((cid) => {
    const c = cById.get(cid) || {};
    const mult = Math.max(1, Math.round(Number(c.multiplier) || 1));
    const mine = unit.filter((s) => condOfRoom.get(s.srcId) === cid);
    const lanesBy = new Map();
    for (const s of mine) lanesBy.set(s.srcId, (lanesBy.get(s.srcId) || 0) + 1);
    const netSf = rooms.filter((r) => r.condId === cid).reduce((n, r) => n + (Number(r.areaSf) || 0), 0) * (Number(c.multiplier) || 1);
    const seam = plan.seamLfByCond[cid] || 0;
    return { tag: c.finish_tag || cid, mult, rooms: lanesBy.size, net_sy: r1(netSf / 9), lanes_one_unit: mine.length,
      seamed_rooms: [...lanesBy.values()].filter((n) => n > 1).length, seam_lf_one_unit: r2(seam), seam_lf_all_units: r2(seam * mult) };
  });
}

// One summary row per plan in the plan's sell unit — the golden table.
export function summarizePlan(p, { seamLfForStrips } = {}) {
  const r1 = (v) => Math.round(v * 10) / 10, r2 = (v) => Math.round(v * 100) / 100;
  const unitStrips = p.layout.strips.filter((s) => !s.copy);
  return {
    tag: p.finishTag, unit: p.priceUnit, conditions: p.condIds.length, units: p.units, rooms: p.rooms, room_copies: p.roomCopies,
    net: r1(p.netQty), plain: r1(p.layout.pattern ? p.orderQty * (p.plainLf / p.orderLf || 0) : p.orderQty), order: r1(p.orderQty),
    order_lf: r2(p.orderLf), plain_lf: r2(p.plainLf), over_net_pct: r1((p.orderQty / p.netQty - 1) * 100),
    cuts: p.cuts, lanes_one_unit: unitStrips.length, seamed_rooms: p.seamedRooms, rolls: p.rolls,
    seam_lf_one_unit: r2(Object.values(p.seamLfByCond).reduce((a, b) => a + b, 0)),
    seam_lf_all_units: seamLfForStrips ? seamLfForStrips(p.layout.strips) : null,
    runs: p.runs, warnings: (p.warnings || []).map((w) => w.code),
  };
}
