// Changing a condition's measure (Area / Linear / Count / Volume) after it was made (live test 60). A condition with no
// takeoff takes any measure its trade offers. One with takeoff changes only where every shape converts to the new
// measure without guessing:
//   area ↔ volume   the same floor outlines (a volume is area × depth): nothing on the plan moves;
//   area → linear   each outline becomes the run around its edge (its perimeter): a plain closed outline only;
//   linear → area   each run becomes the outline it encloses: only a run that closes on its own first point;
//   count ↔ any     never: a count is points, with no outline or run.
// A flooring condition (no trade) measures by its type; it only switches between a count and its type's measure, and
// only while it has no takeoff. Pure (scripts/test_measure_change.mjs). The canvas confirms a conversion before it applies it.
import { tx } from "../i18n/index.js";
import { measureChoices, normalizeMeasure } from "./conditionDefaults.js";
import { policyFor } from "./measurePolicy.js";

const AREA_ROLES = new Set(["floor_area", "deduct"]);
const CLOSE_EPS = 1e-6;
const closes = (verts) => Array.isArray(verts) && verts.length >= 4
  && Math.hypot(verts[0][0] - verts[verts.length - 1][0], verts[0][1] - verts[verts.length - 1][1]) <= CLOSE_EPS;

// Why a takeoff cannot move to or from a count, said from the condition's own measure: an Area condition read "A count
// marks points…", about a measure it is not (QA walk 2026-12-15).
function countBlock(from) {
  if (from === "count") return tx("A count marks points; its takeoff has no outline or run to convert. Remove the takeoff first, or make a new condition.");
  if (from === "linear") return tx("This condition's takeoff is runs, and a count is points: a run does not convert to one. Remove the takeoff first, or make a new condition.");
  return tx("This condition's takeoff is outlines, and a count is points: an outline does not convert to one. Remove the takeoff first, or make a new condition.");
}

/** The condition's current measure: its own measure_kind (a trade condition, a flooring count), else what its flooring type
 *  measures on the canvas (measurePolicy: a base or a transition is a run, LF), else area. A base condition from a finish
 *  schedule (NG-RB-4) showed "Area (SF)" with Linear greyed out though it measured LF (live test 2026-12-15). */
export const conditionMeasure = (cond) => {
  if (cond?.measure_kind) return normalizeMeasure(cond.measure_kind);
  return normalizeMeasure(!cond?.trade && policyFor(cond)?.tool === "linear" ? "linear" : "area");
};

/** Why `cond` cannot change to `to` with these shapes, or "" when it can. `shapes`: the condition's own shapes. */
export function measureChangeBlock(cond, to, shapes = []) {
  const from = conditionMeasure(cond);
  if (!cond || from === to) return "";
  const own = (shapes || []).filter((s) => s.condition_id === cond.id);
  if (!cond.trade) {
    if (to === "linear" || (from !== "count" && to !== "count")) return tx("A flooring condition's measure follows its type: change the Type instead.");
    return own.length ? countBlock(from) : "";
  }
  if (!measureChoices(cond.trade).includes(to)) return tx("This trade does not offer that measure.");
  if (!own.length) return "";
  if (from === "count" || to === "count") return countBlock(from);
  const areaLike = (m) => m === "area" || m === "volume";
  if (areaLike(from) && areaLike(to)) {
    return own.every((s) => AREA_ROLES.has(s.measure_role || "floor_area")) ? ""
      : tx("Wall areas on this condition have no floor outline to measure as a volume.");
  }
  if (areaLike(from) && to === "linear") {
    if (own.some((s) => (s.measure_role || "floor_area") !== "floor_area")) return tx("Only plain floor outlines convert to a run; this condition has cutouts or wall areas.");
    if (own.some((s) => s.verts_norm_holes?.length || s.curved)) return tx("An outline with holes or curves has no single run around it.");
    return "";
  }
  if (from === "linear" && areaLike(to)) {
    if (own.some((s) => s.measure_role !== "linear" || s.curved || !closes(s.verts_norm))) return tx("Only a run that closes on its own start point encloses an outline; draw the area instead.");
    return "";
  }
  return tx("This takeoff does not convert to that measure.");
}

/** Every measure the condition's trade offers, each with why it is not available ("" when it is). */
export function measureOptions(cond, shapes = []) {
  const choices = measureChoices(cond?.trade ? cond.trade : "flooring");
  return choices.map((m) => ({ measure: m, current: m === conditionMeasure(cond), block: measureChangeBlock(cond, m, shapes) }));
}

/** The condition fields the change writes: a trade condition's measure_kind; a flooring one is a count or not. */
export function measurePatch(cond, to) {
  if (cond?.trade) return { measure_kind: to };
  return { measure_kind: to === "count" ? "count" : undefined };
}

/** The shapes after the change (only the condition's own move), and how many of them changed geometry. Throws when
 *  measureChangeBlock refuses. */
export function convertMeasure(cond, to, shapes = []) {
  const block = measureChangeBlock(cond, to, shapes);
  if (block) throw new Error(block);
  const from = conditionMeasure(cond);
  let converted = 0;
  const next = (shapes || []).map((s) => {
    if (s.condition_id !== cond.id) return s;
    if (from !== "linear" && to === "linear") {
      converted++;
      return { ...s, measure_role: "linear", verts_norm: [...s.verts_norm, s.verts_norm[0]] };
    }
    if (from === "linear" && to !== "linear") {
      converted++;
      return { ...s, measure_role: "floor_area", verts_norm: s.verts_norm.slice(0, -1) };
    }
    return s;
  });
  return { shapes: next, converted };
}
