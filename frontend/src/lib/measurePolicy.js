// Measurement policy — which measure basis a condition's flooring type allows.
// Hard rules: base of ANY type and transitions are
// LINEAR-only; LVT is AREA-only; floor finishes are never counted. A wrong basis is a silently wrong bid (900 SF
// of wall base prices nothing like 900 LF), so the tool palette enforces the
// rule instead of trusting recall. Types not listed here are unrestricted.
// Pure, zero imports — shared by the canvas toolbar, its keyboard map, and the
// commit guards.
import { tx } from "../i18n/index.js";

// draw tool id → the measure_role it mints. Tools that don't mint a measure
// (select, calibrate, markups, zone — zone entries carry their own roles) are
// absent and never gated.
export const TOOL_ROLE = {
  oneclick: "floor_area",
  area: "floor_area",
  rect: "floor_area",
  deduct: "deduct",
  "deduct-rect": "deduct",
  linear: "linear",
  trace: "linear",      // Trace line: one click follows a drawn line — a linear measure like any other
  curve: "linear",
  surface: "surface_area",
  count: "count",
};

const LINEAR_ONLY = { roles: ["linear"], tool: "linear", unit: "LF", toolLabel: "Linear" };
const AREA_ONLY = { roles: ["floor_area", "deduct"], tool: "area", unit: "SF", toolLabel: "Area" };

// A floor finish is measured, never counted (live 2026-10-21: a symbol sweep on the public demo counted 5 pieces of
// mechanical equipment into CPTT-1, a carpet tile condition of type "unknown", because an unlisted type allowed any
// role). Stairs (per step), rubber (stair treads), tile and stone (accent pieces) and "other" keep counts.
const NO_COUNT = { roles: ["floor_area", "deduct", "linear", "surface_area"], tool: "area", unit: "SF or LF", toolLabel: "Area or Linear" };

export const MEASURE_POLICY = {
  base: LINEAR_ONLY,
  transition: LINEAR_ONLY,
  lvt: AREA_ONLY,
  unknown: NO_COUNT,
  carpet_tile: NO_COUNT,
  carpet: NO_COUNT,
  vct: NO_COUNT,
  sheet_vinyl: NO_COUNT,
  hardwood: NO_COUNT,
  epoxy: NO_COUNT,
  terrazzo: NO_COUNT,
  polished_concrete: NO_COUNT,
};

const GENERIC_POLICY = {
  linear: LINEAR_ONLY,
  area: { ...AREA_ONLY, roles: ["floor_area", "surface_area", "deduct"] },
  volume: { ...AREA_ONLY, unit: "CY (area × depth)", roles: ["floor_area", "deduct"] },
  count: { roles: ["count"], tool: "count", unit: "EA", toolLabel: "Count" },
  each: { roles: ["count"], tool: "count", unit: "EA", toolLabel: "Count" },
};
// A Flooring condition the estimator created AS a count (thresholds, transition pieces, stair nosings — UI rewrite
// 2026-10-30, audit #57) is counted whatever its finish type: the choice was made on purpose in the Add condition
// dialog. A floor finish that was not created as a count still refuses counts (the CPTT-1 sweep above).
const FLOORING_COUNT = { roles: ["count"], tool: "count", unit: "EA", toolLabel: "Count" };
// Accept legacy type strings as well as a condition, so existing callers retain their policy.
export const policyFor = (condition) => typeof condition === "object" && condition
  ? (condition.trade ? GENERIC_POLICY[condition.measure_kind] || null
    : condition.measure_kind === "count" ? FLOORING_COUNT : MEASURE_POLICY[condition.flooring_type] || null)
  : MEASURE_POLICY[condition] || null;

// the canonical tool for a role — the inverse of TOOL_ROLE, one tool per role
export const ROLE_TOOL = {
  floor_area: "area",
  deduct: "deduct",
  linear: "linear",
  surface_area: "surface",
  count: "count",
};

export function roleAllowed(flooringType, role) {
  const p = policyFor(flooringType);
  return !p || !role || p.roles.includes(role);
}

// The Eraser mints nothing (eraser-v2: it CUTS what is already on the sheet
// and leaves no shape behind), so no condition's measure policy has standing
// over it — a base condition being "LF only" was disabling the eraser rail
// while the estimator was trying to pull a stretch of base back out. It is
// armed from the condition bar but it answers to the SHEET.
export const CUT_TOOLS = new Set(["deduct", "deduct-rect"]);

export function toolAllowed(flooringType, toolId) {
  if (CUT_TOOLS.has(toolId)) return true;
  return roleAllowed(flooringType, TOOL_ROLE[toolId]);
}

// One sentence for toasts/tooltips: why the tool is off, what to use instead.
export function policyMessage(cond) {
  const p = policyFor(cond);
  if (!p) return "";
  const who = cond?.finish_tag || "This condition";
  const kind = cond?.trade || cond?.measure_kind === "count" ? `${/^[aeiou]/i.test(String(cond.measure_kind)) ? "an" : "a"} ${cond.measure_kind} condition` : String(cond?.flooring_type || "").replace(/_/g, " ");
  return tx("{{who}} is {{kind}} — measured in {{unit}} only. Use {{toolLabel}}.", { who, kind, unit: p.unit, toolLabel: p.toolLabel });
}

// The unit each measure role is booked in (the rail's SF / LF / EA).
const ROLE_UNIT = { floor_area: "SF", deduct: "SF", surface_area: "SF", linear: "LF", count: "EA" };

// Why the takeoffs in `moving` cannot move to `cond`, or "" when they can (W2: an area outline moved under a linear
// condition summed on the rail as "768 SF · 175 LF"). The same rule drawing follows (roleAllowed): a condition takes only
// the measures its policy names, and an unrestricted one takes any. Nothing is converted on a move; changing a
// condition's own measure is lib/measureChange.js. A shape with no role is a floor outline. The canvas refuses every
// reassign through this (dispatchShape); backend/shape_measure.py refuses the same move on save.
export function reassignBlock(cond, moving = []) {
  const p = cond ? policyFor(cond) : null;
  if (!p) return "";
  const off = (moving || []).filter((s) => s && !p.roles.includes(s.measure_role || "floor_area"));
  if (!off.length) return "";
  const who = cond.finish_tag || tx("This condition");
  const have = [...new Set(off.map((s) => ROLE_UNIT[s.measure_role || "floor_area"] || s.measure_role))].join(" / ");
  return off.length === 1 && (moving || []).length === 1
    ? tx("Not moved: {{who}} is measured in {{unit}} only, and this takeoff is measured in {{have}}. Move it to a condition measured in {{have2}}.", { who, unit: p.unit, have, have2: have })
    : tx("Not moved: {{who}} is measured in {{unit}} only, and {{n}} of these takeoffs are measured in {{have}}. Move them to a condition measured in {{have2}}.", { who, unit: p.unit, n: off.length, have, have2: have });
}

// Which tool to arm when the estimator ACTIVATES a condition.
//
// A condition already taken off as area should come up as area the next time it is clicked, and
// a linear one (e.g. CWB-1) as linear. Re-picking the tool per
// condition is both a click nobody should have to make and a real risk: the tool is global, so
// clicking a wall base while Area is still armed from the last floor invites 900 SF of base.
//
// Precedence, most specific first:
//   1. the tool used for THIS condition in this session — keeps Rectangle from silently
//      becoming Area just because they mint the same role;
//   2. the role its existing shapes were drawn in — this is what makes the memory work on a
//      takeoff done weeks ago, with no new field on the annotations schema to migrate;
//   3. the type's policy default (base/transition → Linear, LVT → Area).
//
// Everything is filtered through toolAllowed, so a remembered basis can never reintroduce one
// the policy forbids: a base condition carrying a legacy floor_area shape still arms Linear.
// Returns "" when there is nothing to say, and the caller leaves the tool alone.
export function preferredTool({ flooringType, recentRole, sessionTool } = {}) {
  const ok = (t) => !!t && !!TOOL_ROLE[t] && toolAllowed(flooringType, t);
  if (ok(sessionTool)) return sessionTool;
  const fromRole = recentRole ? ROLE_TOOL[recentRole] : "";
  if (ok(fromRole)) return fromRole;
  const p = policyFor(flooringType);
  return p ? p.tool : "";
}

// The measure-kind of a condition minted for a system a picked run names (Pick run by system: "HW → new HW"): like the
// active condition, which already takes runs. A trade condition passes its trade/kind/params (the generic input); a
// trade-less one (a flooring or untyped condition) passes its flooring type and kind, so a flooring-default project
// mints the same kind; on a project whose default is a trade the canvas mints that trade LINEAR. Before, a trade-less
// active condition there minted the default General Area condition, which cannot take runs, and the HW runs went
// silently into the active condition instead (e2e pick-by-system).
export function runConditionLike(active) {
  if (!active) return { generic: null, kind: null };
  if (active.trade) return { generic: { trade: active.trade, measure_kind: active.measure_kind, params: active.params }, kind: null };
  return { generic: null, kind: { flooring_type: active.flooring_type || "", ...(active.measure_kind ? { measure_kind: active.measure_kind } : {}) } };
}
