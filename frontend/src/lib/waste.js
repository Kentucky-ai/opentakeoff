// The waste ladder — where a condition's finish waste % comes from.
//
// The company default is a starting point; each estimator can set their own.
// First rung that applies wins (docs/design/WASTE_AND_CONTAINERS.md):
//
//   layout     a real layout exists — the layout IS the waste, no % on top. Roll goods (the finish
//              prices its cut plan, engines/takeoff.py _roll_plan_qty) and, when a tile condition
//              opts in, the TILE LAYOUT (lib/tile/tileJob.js → _tile_plan_qty). A tile condition's
//              row keeps its stamped % — it is what prices while the layout is stale or missing.
//   condition  set on this condition by hand (an edit, a play, an accepted agent row).
//   estimator  the estimator's own default (My settings → backend user_prefs.json).
//   company    the company default (Company standards, 8%).
//
// The default rungs are STAMPED on the primary row when a condition is minted — `waste_pct`
// plus `waste_src` / `waste_by` — so every reader of `waste_pct` (commit, engine, totals,
// xlsx, capture, the MCP server) is unchanged, and a default changed tomorrow never quietly
// re-prices today's bid. A condition minted before the ladder carries no `waste_default`,
// and nothing here touches it: existing bids keep their stored waste.
//
// Pure — no React, no fetch. MIRRORS backend/waste_rules.py (apply_to_condition);
// scripts/test_waste.mjs and backend/tests/test_waste_rules.py pin the same cases.

import { isRollType } from "./rollgoods.js";
import { isLayoutOn } from "./tile/tileJob.js";
import { primarySpecRow } from "./buildup.js";
import { tx } from "../i18n/index.js";

// Types whose primary material is not a cut field good: transitions are bought in sticks
// (the drop is the waste), stairs are labor + counted pieces. No default rides on them.
export const NO_DEFAULT_TYPES = ["transition", "stairs"];
// Counted things (bolts, devices, fixtures, sleeves) are bought by the count: the company's default % never rides on top
// (concrete and painting trade checks 2026-11-21: 32 anchor bolts ordered as 33.6). A % typed on the condition still applies.
export const COUNTED = ["count", "each"];

/** The stamp a NEW condition carries: the minting estimator's rung (mine, else company).
 *  `prefs` is GET /api/me/prefs. Null when prefs never loaded — the condition then mints
 *  exactly as before the ladder (no stamp, no default), rather than guessing a number. */
export function wasteStamp(prefs) {
  if (!prefs || !(Number(prefs.effective_waste_pct) >= 0)) return null;
  return {
    pct: Math.round(Number(prefs.effective_waste_pct) * 1e4) / 1e6,   // percent → fraction
    source: prefs.source === "estimator" ? "estimator" : "company",
    by: prefs.source === "estimator" ? (prefs.by || prefs.name || "") : "",
  };
}

/** Apply a condition's `waste_default` to its primary row. Returns the SAME object when
 *  nothing changes (so a caller can skip a setState), else a new condition. Rules, in order:
 *   • no waste_default (minted before the ladder)           → untouched
 *   • row source "condition" (the estimator's own)           → untouched
 *   • no source but a non-zero waste (a play, an accepted row) → marked "condition", value kept
 *   • otherwise the rung for the CURRENT type: roll goods → layout at 0; transition/stairs →
 *     untouched; anything else → the stamped default. */
export function applyWasteDefault(cond) {
  const stamp = cond?.waste_default;
  if (!stamp || typeof stamp !== "object") return cond;
  const ft = cond.flooring_type || "unknown";
  const rows = cond.buildup || [];
  const row = primarySpecRow(rows, ft);
  if (!row) return cond;
  const src = row.waste_src || "";
  if (src === "condition") return cond;
  let want;
  if (!src && Number(row.waste_pct) > 0) want = { waste_src: "condition" };
  else if (NO_DEFAULT_TYPES.includes(ft)) return cond;
  else if (isRollType(ft)) want = { waste_pct: 0, waste_src: "layout", waste_by: "" };
  // a counted item is bought or done whole: 7 doors are 7, not 7.7 (trade check 2026-11-21; the server's own add
  // route already leaves counts out of the default). Typing a waste on the condition still overrides it.
  else if (row.basis === "count" || COUNTED.includes(cond.measure_kind)) {
    // concrete b9738ecc + painting: the company % never rides on a counted item; one with none is left as it is
    if (!(Number(row.waste_pct) > 0)) return cond;
    want = { waste_pct: 0, waste_src: "count", waste_by: "" };
  }
  else want = { waste_pct: Number(stamp.pct) || 0, waste_src: stamp.source || "company", waste_by: stamp.by || "" };
  if (Object.entries(want).every(([k, v]) => (row[k] ?? (k === "waste_by" ? "" : undefined)) === v)) return cond;
  return { ...cond, buildup: rows.map((r) => (r === row ? { ...r, ...want } : r)) };
}

/** Every condition through applyWasteDefault; returns the SAME array when nothing moved. */
export function applyWasteDefaults(conds) {
  let changed = false;
  const next = (conds || []).map((c) => {
    const n = applyWasteDefault(c);
    if (n !== c) changed = true;
    return n;
  });
  return changed ? next : conds;
}

/** A typed waste PERCENT as the stored fraction, or null when it is over 100% (refused, as the libraries refuse it:
 *  flooring trade check 2026-11-21 typed 500% and the finish priced at six times its area). Blank or junk reads 0 and a
 *  negative number 0, as the inputs always did. */
export function wasteFraction(pct) {
  const v = Math.max(0, parseFloat(pct) || 0);
  return v > 100 ? null : v / 100;
}

/** The patch a HAND edit of a row's waste carries: the value becomes this condition's own. */
export const wasteEditPatch = (fraction) => ({ waste_pct: fraction, waste_src: "condition", waste_by: "" });

/** PATTERN WASTE (accurate cut plan, plus 10% on top, with the decision to leave it off
 *  left to the estimator). For a patterned roll-goods condition on a project whose
 *  `pattern_waste` rule is "decision", the finish orders its cut plan + 10% — the Decision's answer
 *  says whether (A keep, on the cut plan · B leave it off · C keep, on the net). `rules` is GET
 *  /api/projects/{id}/estimating-rules; the Decision is found by the condition's tag. Null when the
 *  rule does not apply (an old project, no repeat, not roll goods). */
export function patternWasteOf(cond, rules) {
  if (!cond || !isRollType(cond.flooring_type || "") || rules?.modes?.pattern_waste !== "decision") return null;
  if (!(Number(cond.roll_setup?.pattern_repeat_length_in) > 0)) return null;
  const tag = String(cond.finish_tag || "");
  const hit = (rules.pattern || []).find((p) => (p.condition_tags || []).includes(tag) || p.finish_tag === tag) || null;
  const choice = hit?.choice || "A";
  const base = hit ? hit.base ?? null : "cut_plan";
  return { choice, base, decided: hit?.status === "decided", raised: !!hit?.raised, questionId: hit?.question_id || "",
    finishTag: hit?.finish_tag || tag, pct: 10 };
}

/** Which rung a condition's waste reads from, for the chip. `me` = the viewer's name, so an
 *  estimator default reads "mine" to its owner and "<first name>'s" to anyone else. `rules` (the
 *  project's estimating rules) adds the pattern-waste Decision to a patterned carpet's layout rung.
 *  { level, label, title } — level is one of layout | condition | estimator | company | none. */
export function wasteSourceOf(cond, me = "", rules = null, tile = null) {
  const ft = cond?.flooring_type || "unknown";
  const row = primarySpecRow(cond?.buildup || [], ft);
  const pct = row ? Math.round((Number(row.waste_pct) || 0) * 1e4) / 100 : 0;
  // TILE LAYOUT (opt-in): `tile` is the job's figure for this condition ({ wastePct, error }) when
  // the canvas has laid it; the row's own % stays stored and prices only while the layout can't.
  if (isLayoutOn(cond) && (!row || row.role === "finish")) {
    const lw = tile && !tile.error && Number.isFinite(tile.wastePct) ? Math.round(tile.wastePct * 1e4) / 100 : null;
    return { level: "layout", label: lw != null ? tx("tile layout {{lw}}%", { lw }) : tx("tile layout"), pct: lw ?? 0, tile: true,
      title: lw != null
        ? tx("Tile layout: the finish orders the laid tiles — a whole tile for every full piece and every cut, offcuts reused — {{lw}}% over the laid net. No % rides on top. (Should the layout go stale, the line prices the net + this row's {{pct}}% and says so.)", { lw, pct })
        : tx("Tile layout is ON but not figured yet{{v1}} — until it is, the line prices the net + this row's {{pct}}%.", { v1: tile?.error ? ` (${tile.error})` : "", pct }) };
  }
  if (isRollType(ft) && (!row || row.role === "finish")) {
    const pw = patternWasteOf(cond, rules);
    if (pw) {
      const state = pw.decided ? `decided ${pw.choice}` : pw.raised ? `carried ${pw.choice} — the Decision is open` : "carried A — the Decision is raised on the next save";
      return pw.base
        ? { level: "layout", label: tx("layout + 10%{{v1}} (decision)", { v1: pw.base === "net" ? " " + tx("of net") : "" }), pct: 10, pattern: pw,
          title: tx("Patterned carpet: the finish orders its CUT PLAN (the repeat figured into every drop) + 10% on {{v1}} — never a flat allowance. {{state}}. Change it on the Decisions tab or here.", { v1: pw.base === "net" ? tx("the net") : tx("the cut plan"), state }) }
        : { level: "layout", label: tx("layout · 10% off (decision)"), pct: 0, pattern: pw,
          title: tx("Patterned carpet: the 10% pattern waste is LEFT OFF ({{state}}) — the finish orders its cut plan as figured.", { state }) };
    }
    return { level: "layout", label: tx("layout"), pct: 0,
      title: tx("Roll goods: the finish prices its CUT PLAN — seams, tucks and pattern match are the waste, so no % rides on top. (Should the plan go stale, the line prices the net plus this row's % and says so on the estimate.)") };
  }
  if (!row) return { level: "none", label: "", pct: 0, title: "" };
  const src = row.waste_src || "";
  if (src === "estimator") {
    const by = row.waste_by || "";
    const mine = !by || (me && by === me);
    return { level: "estimator", label: mine ? tx("mine") : tx("{{v1}}'s", { v1: by.split(" ")[0] }), pct,
      title: tx("{{pct}}% — {{v1}} default waste (My settings), stamped when this condition was made. Type a number to make it this condition's own.", { pct, v1: mine ? "your" : `${by}'s` }) };
  }
  if (src === "company") {
    return { level: "company", label: tx("company"), pct,
      title: tx("{{pct}}% — the company default waste (Company standards), stamped when this condition was made. Set your own in My settings, or type a number for this condition.", { pct }) };
  }
  if (src === "count") {
    return { level: "count", label: tx("whole units"), pct, title: tx("Counted items are ordered whole: no % rides on top. Type a number to give this condition its own waste.") };
  }
  if (src === "layout") {
    return { level: "layout", label: tx("layout"), pct, title: tx("Layout-derived: no % rides on top of the layout.") };
  }
  return { level: "condition", label: tx("this condition"), pct,
    title: src ? tx("{{pct}}% — set on this condition.", { pct }) : tx("{{pct}}% — this condition's stored waste (set before waste defaults existed; kept exactly as it was).", { pct }) };
}

// A typed waste percent (plumbing trade check 2026-11-21: "-10" was saved as 0 over a 5% waste and "500" as 500 %, with
// no word). -> { fraction } to save, { pending: true } while the box is blank or mid-typing ("", "-", "."), or { error }
// to show beside the box, the saved value left as it is. Waste is 0 to 100 % of the quantity.
export function parseWastePct(raw) {
  const s = String(raw ?? "").trim();
  if (s === "" || s === "-" || s === "." || s === "-.") return { pending: true };
  const v = Number(s);
  if (!Number.isFinite(v)) return { error: tx("Type a number, 0 to 100.") };
  if (v < 0) return { error: tx("Waste can't be negative. Type 0 to 100.") };
  if (v > 100) return { error: tx("Waste is at most 100 %. Type 0 to 100.") };
  return { fraction: v / 100 };
}
