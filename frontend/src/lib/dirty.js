import { normTag } from "./tags.js";
import { tx } from "../i18n/index.js";
import { plural } from "./vocabulary.js";
// Has this condition changed since the last time it was committed?
//
// Why this exists: the canvas AUTOSAVES to annotations.json on every edit, but
// `ScopeItem.measure` and `ScopeItem.buildup` are written ONLY by Send to Scope.
// So a waste typed in the rail, a shape traced, a thinset swapped — all of it
// saves, looks saved, and is not in the bid until the condition is re-committed.
// Nothing said so. One job ran a full session that way (three conditions
// traced, nothing in the model, Estimates empty and no reason given); another went
// out waste-free with 10% sitting in the rail. Same seam both times.
//
// The fix is not auto-commit — the commit is an ASSIGNMENT that reconciles
// conditions onto scope items, and firing it mid-trace would rewrite the bid
// from a half-drawn polygon. The fix is to make the gap VISIBLE: fingerprint
// what a commit would send, stamp that fingerprint on the condition when the
// commit succeeds, and compare on every render.
//
// The fingerprint covers exactly what changes a committed quantity — nothing
// else, or cosmetic edits (colour, hatch, pin) would read as unsent work.

// Fields on a build-up row that move a number. `item`/`unit` ride along because
// swapping a product swaps the row the estimate prices, even at equal coverage.
const BU_FIELDS = ["key", "item", "role", "unit", "basis", "coverage", "seam_factor", "waste_pct", "product_key"];

// Fields on a shape that move a number. Geometry is represented by its COMPUTED
// quantities rather than its vertices: a vertex nudge that doesn't change the
// area doesn't change the bid, and `computed` is what the commit actually sums.
const SHAPE_FIELDS = ["id", "measure_role", "height_ft", "cuts_shape_id"];

// Bid-alternate membership moves a number (it moves a quantity between the base and an
// alternate), so it is in the fingerprint — but ONLY when set, so every condition
// committed before alternates existed keeps the fingerprint it was stamped with.
const altPart = (o) => {
  const a = String(o?.alternate || "").trim();
  const d = Array.isArray(o?.deduct_alternates) ? o.deduct_alternates.filter(Boolean) : [];
  return a ? `alt=+${a}` : d.length ? `alt=-${[...d].sort().join("+")}` : "";
};

// A membrane row figured as a cut plan (#363/#364, `roll_profile`) prices one line per stock
// roll instead of ceil(area ÷ coverage): ticking "figure as rolls", or changing the preset,
// splices or lap, moves the number. Since #366 the canvas only saves to the estimate when a
// condition reads unsent, so a profile edit that left the fingerprint alone kept pricing the
// coverage row while the bar said "Saved to estimate ✓". Like altPart: ONLY when set, so every
// row committed without a profile keeps the fingerprint it was stamped with.
const stable = (v) => (v && typeof v === "object"
  ? (Array.isArray(v) ? `[${v.map(stable).join(",")}]`
    : `{${Object.keys(v).sort().map((k) => `${k}:${stable(v[k])}`).join(",")}}`)
  : JSON.stringify(v ?? null));
const profilePart = (b) => [b?.roll_profile && typeof b.roll_profile === "object" ? `rp=${stable(b.roll_profile)}` : "",
  b?.purchase_calculation ? `purchase=${stable(b.purchase_calculation)}` : ""].filter(Boolean).join(",");
const costPart = (row) => ["cost_category", "cost_code", "cost_item_ref", "productivity_ref", "qty_formula", "formula_dimension", "formula_unit", "hours"]
  .filter((field) => row[field] != null && row[field] !== "")
  .map((field) => `${field}=${stable(row[field])}`).join(",");

function num(v) {
  // 0 and null must not collide — `null` is "not measured", `0` is a measured zero.
  return v === null || v === undefined || v === "" ? "~" : String(Math.round(Number(v) * 100) / 100);
}

/** Stable string describing everything about `cond` + its `shapes` that a
 *  commit would turn into a quantity. Same input → same string, always. */
export function conditionFingerprint(cond, shapes) {
  if (!cond) return "";
  const mine = (shapes || [])
    .filter((s) => s.condition_id === cond.id && s.origin?.reviewed !== false)
    .map((s) => [
      ...SHAPE_FIELDS.map((f) => `${f}=${s[f] ?? "~"}`),
      `sheet=${s.sheet_id ?? "~"}`,
      `a=${num(s.computed?.area_sf)}`,
      `p=${num(s.computed?.perimeter_lf)}`,
      `c=${num(s.computed?.count)}`,
      ...(altPart(s) ? [altPart(s)] : []),
      ...(s.drywall_openings ? [`drywall_openings=${stable(s.drywall_openings)}`] : []),
    ].join(","))
    .sort()                       // shape ORDER is not a quantity
    .join(";");
  const bu = (cond.buildup || [])
    .filter((b) => !(b.origin?.reviewed === false && b.origin?.op === "add"))
    .map((b) => [...BU_FIELDS.map((f) => `${f}=${b[f] ?? "~"}`), ...(altPart(b) ? [altPart(b)] : []),
      ...(profilePart(b) ? [profilePart(b)] : []),
      ...((cond.trade || cond.assembly_id || b.basis === "formula") && costPart(b) ? [costPart(b)] : [])].join(","))
    .sort()                       // row order is presentation, not quantity
    .join(";");
  // scope_item_id: answering the reconcile dialog re-points where the quantity
  // LANDS, so a re-send is genuinely owed even when nothing else moved.
  return [
    `tag=${cond.finish_tag ?? ""}`,
    `si=${cond.scope_item_id ?? ""}`,
    `type=${cond.flooring_type ?? ""}`,
    `mult=${num(cond.multiplier ?? 1)}`,
    `h=${num(cond.height_ft)}`,
    `th=${num(cond.thickness_in)}`,
    `lc=${cond.labor_class ?? ""}`,
    ...(cond.trade ? [`trade=${cond.trade}`, `kind=${cond.measure_kind || "area"}`] : []),
    ...(cond.work_package_id ? [`package=${cond.work_package_id}`] : []),
    ...(Object.keys(cond.params || {}).length ? [`params=${stable(cond.params)}`] : []),
    ...(Object.keys(cond.parameter_metadata || {}).length ? [`parameter_metadata=${stable(cond.parameter_metadata)}`] : []),
    ...(cond.drywall ? [`drywall=${stable(cond.drywall)}`] : []),
    ...(altPart(cond) ? [altPart(cond)] : []),
    // the tile layout opt-in (lib/tile/tileJob.js): it moves the finish line, so a change is owed.
    // Only when present — no condition carried one before tile layout, so nothing reads unsent at deploy.
    ...(cond.tile_setup != null ? [`ts=${stable(cond.tile_setup)}`] : []),
    // a roof edge role (and whether it is measure only) moves the edge in or out of the bid; present only when set
    ...(cond.edge_role ? [`role=${cond.edge_role}${cond.measure_only ? ":mo" : ""}`] : []),
    // a siding feeder (openings, corner runs) with no priced row feeds the card and stays out of the bid (suites/siding.is_feeder)
    ...(String(cond.trade || "").toLowerCase() === "siding" && ["SD-OPEN", "SD-OSC", "SD-ISC"].includes(String(cond.finish_tag || "").toUpperCase().split(/\s+/).join(" "))
      && !(cond.buildup || []).some((r) => r && (r.cost_item_ref || r.productivity_ref || (r.unit_cost != null && r.unit_cost !== ""))) ? ["sdfeed"] : []),
    // the Sitework card's section lines (EW-EG / EW-FG, suites/sitework.is_feeder) feed its cross sections the same way
    ...(["", "general", "sitework", "earthwork", "site", "civil", "grading"].includes(String(cond.trade || "").trim().toLowerCase())
      && ["EW-EG", "EW-FG"].includes(String(cond.finish_tag || "").toUpperCase().split(/\s+/).filter(Boolean).join(" "))
      && !(cond.buildup || []).some((r) => r && (r.cost_item_ref || r.productivity_ref || (r.unit_cost != null && r.unit_cost !== ""))) ? ["swfeed"] : []),
    `S[${mine}]`,
    `B[${bu}]`,
  ].join("|");
}

// ── the roll spec (save safety, 2026-09-27) ──────────────────────────────────
// A carpet / sheet-goods condition's `roll_setup` (width, repeat, match, drop, the #358
// one-piece box) moves the cut plan the finish line prices, so a change to it is owed to the
// estimate. It is NOT in conditionFingerprint: every carpet condition in production was
// stamped without it, and adding it there would read all of them unsent at deploy and
// re-send every open job at once. Instead the spec the estimate was figured on rides the
// condition as `committed_roll_setup`, stamped on the FIRST change (withRollBaseline — the
// canvas panel and the roll endpoint) and by every commit after (stampCommitted, the server's
// fingerprint stamp). A condition without the stamp has never had its spec changed under this
// rule, so it never reads unsent on account of it: nothing moves at deploy.
const ROLL_BASELINE = "committed_roll_setup";
const hasOwn = (o, k) => !!o && Object.prototype.hasOwnProperty.call(o, k);
const rollSig = (v) => stable(v && typeof v === "object" ? v : null);

/** True when this condition's roll spec changed since the estimate last got it. */
export function rollSetupUnsent(cond) {
  return hasOwn(cond, ROLL_BASELINE) && rollSig(cond.roll_setup) !== rollSig(cond[ROLL_BASELINE]);
}

/** The patch to apply to `cond`, with the baseline stamped when this is the first change to
 *  its roll spec (the spec being replaced is the one the estimate was figured on). */
export function withRollBaseline(cond, patch) {
  if (!patch || !hasOwn(patch, "roll_setup") || !cond || hasOwn(cond, ROLL_BASELINE)) return patch;
  return { ...patch, [ROLL_BASELINE]: cond.roll_setup ?? null };
}

/** What a send would carry for this condition, roll spec included — the auto-send key. */
export function sendFingerprint(cond, shapes) {
  return `${conditionFingerprint(cond, shapes)}|rs=${rollSig(cond?.roll_setup)}`;
}

/** A condition the Schedules panel's Yes made from a drawing schedule's row is an estimate line before anything is drawn:
 *  the commit carries it at the schedule's count, or as a line waiting for its quantity (backend _commit_annotations,
 *  "A condition made from a drawing schedule's row"). It is work to send with no shape (QA 2026-12-15: the Estimate
 *  showed 0 lines after Yes until the first shape was measured — nothing sent it). A plan-only one never is. */
const scheduleLine = (c) => !!(c?.schedule_row && typeof c.schedule_row === "object" && String(c.finish_tag || "").trim()
  && !c.not_priced);

/** Ids of conditions holding work that Send to Scope has not carried into the
 *  model yet. A condition with no shapes is NOT dirty — there is nothing to
 *  send, and flagging every empty placeholder would train the eye to ignore
 *  the marker (which is the only thing it has to do). A schedule condition is
 *  the exception (scheduleLine): it is an estimate line with nothing drawn. */
export function dirtyConditionIds(conditions, shapes) {
  const out = new Set();
  for (const c of conditions || []) {
    if (!(shapes || []).some((s) => s.condition_id === c.id && s.origin?.reviewed !== false) && !c.committed_fp
      && !scheduleLine(c)) continue;
    if (conditionFingerprint(c, shapes) !== (c.committed_fp || "") || rollSetupUnsent(c)) out.add(c.id);
  }
  return out;
}

/** Post-commit stamp: mark exactly the conditions the server says it committed.
 *  Driven off the commit RESPONSE (`cond_ids`), never off what we hoped would
 *  land — a condition the server skipped must keep reading unsent.
 *
 *  Falls back to finish_tag only for a backend that predates `cond_ids`, so a
 *  server one deploy behind degrades to tag matching instead of marking
 *  everything permanently unsent. */
export function stampCommitted(conditions, shapes, committed, nowIso) {
  const rows = committed || [];
  const ids = new Set(rows.flatMap((c) => c.cond_ids || []));
  const tags = ids.size ? new Set() : new Set(rows.map((c) => c.finish_tag).filter(Boolean));
  return (conditions || []).map((c) => (
    (ids.has(c.id) || tags.has(c.finish_tag)) && !(conditionFingerprint(c, shapes) === c.committed_fp && !rollSetupUnsent(c)
      && (c.roll_setup == null || hasOwn(c, ROLL_BASELINE)))   // a re-send of the same numbers stamps nothing (no write)
      ? { ...c, committed_fp: conditionFingerprint(c, shapes), committed_at: nowIso,
        // the spec this commit figured becomes the baseline (only where there is a spec or a
        // baseline already — a condition with neither gets one on its first change)
        ...((c.roll_setup != null || hasOwn(c, ROLL_BASELINE)) ? { [ROLL_BASELINE]: c.roll_setup ?? null } : {}) }
      : c
  ));
}

/** Scope items the estimate still prices from the canvas although no condition on the canvas maps to them any more: a
 *  condition deleted after it was sent. The canvas sends that removal itself once its edits settle, but only from memory;
 *  leave the canvas sooner and the deleted condition's lines stayed priced in the bid with nothing unsent shown
 *  (doors trade check 2026-11-21: a 2 EA hardware set deleted, still $1,046.58 in the estimate). [{ id, tag }]. */
export function removedScopeItems(model, conditions, orphans = []) {
  const tags = new Set((conditions || []).map((c) => normTag(c.finish_tag)).filter(Boolean));
  const linked = new Set((conditions || []).map((c) => c.scope_item_id).filter(Boolean));
  const measured = (model?.scope_items || []).filter((si) => {
    const m = si?.measure || {};
    if (m.source !== "canvas" || !["area_sf", "perimeter_lf", "wall_sf", "count", "volume_cy"].some((k) => Number(m[k]) > 0)) return false;
    return !linked.has(si.id) && !tags.has(normTag(si.finish_tag));
  }).map((si) => ({ id: si.id, tag: si.finish_tag || "untitled", removed: true }));
  // ... and those with no quantity left, which the server names (priced estimate `canvas_orphans`): a deleted schedule
  // condition's "needs a quantity" lines stayed in the estimate, where nothing could edit or delete them (tester
  // 2026-12-15). Only items still in the model and claimed by no condition here.
  const inModel = new Set((model?.scope_items || []).map((si) => si.id));
  const seen = new Set(measured.map((x) => x.id));
  const left = (orphans || []).filter((o) => o?.id && inModel.has(o.id) && !seen.has(o.id) && !linked.has(o.id)
    && !tags.has(normTag(o.tag))).map((o) => ({ id: o.id, tag: o.tag || "untitled", removed: true }));
  return [...measured, ...left];
}

/** What the toast says once the estimate took the canvas's changes (`unsent`: canvasState.unsent; `tags`: what a forced
 *  Bring in names when nothing reads unsent). A condition deleted on the canvas left the estimate and is said so, never
 *  "brought into the estimate" (tester W8: D-1 and G-1, deleted, read "2 conditions brought into the estimate"). */
export function sendToastText(unsent = [], tags = []) {
  const brought = unsent.length ? unsent.filter((c) => !c.removed).map((c) => c.tag) : tags || [];
  const gone = unsent.filter((c) => c.removed).map((c) => c.tag);
  return [brought.length ? tx("{{plural}} brought into the estimate: {{tags2}}. Review the changed lines.", { plural: plural(brought.length, "condition"), tags2: brought.join(", ") }) : "",
    gone.length ? tx("{{gone2}} {{v1}} deleted on the canvas: {{v2}} quantities leave the estimate.", { gone2: gone.join(", "), v1: gone.length === 1 ? "was" : "were", v2: gone.length === 1 ? "its" : "their" }) : ""]
    .filter(Boolean).join(" ");
}
